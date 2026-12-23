from __future__ import annotations

import asyncio
import math
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

DEFAULT_API_URL = "https://api.mineseedfinder.com"

# Legenda do /GetBiomes (outputformat=json): um caractere por amostra.
BIOME_CHARS: dict[str, str] = dict(
    zip(
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz012345",
        (
            "ocean plains desert windswept_hills forest taiga swamp river frozen_ocean "
            "frozen_river snowy_plains mushroom_fields beach jungle sparse_jungle deep_ocean "
            "stony_shore snowy_beach birch_forest dark_forest snowy_taiga old_growth_pine_taiga "
            "windswept_forest savanna savanna_plateau badlands wooded_badlands warm_ocean "
            "lukewarm_ocean cold_ocean deep_warm_ocean deep_lukewarm_ocean deep_cold_ocean "
            "deep_frozen_ocean sunflower_plains windswept_gravelly_hills flower_forest ice_spikes "
            "old_growth_birch_forest old_growth_spruce_taiga windswept_savanna eroded_badlands "
            "bamboo_jungle dripstone_caves lush_caves meadow grove snowy_slopes jagged_peaks "
            "frozen_peaks stony_peaks deep_dark mangrove_swamp cherry_grove pale_garden "
            "dappled_forest ice_caves sulfur_caves"
        ).split(),
    )
)

BIOME_SCALE = 16          # blocos entre amostras (máximo aceito pela API)
BIOME_TILE_SIZES = (200, 100)  # amostras por lado; 100 se o servidor recusar 200
BIOME_MAX_TILES = 64


class SeedFinderAPIError(RuntimeError):
    """Erro retornado pela API do MineSeedFinder."""

    def __init__(self, status_code: int, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


def _to_mc_param(edition: str, version: str | None = None) -> str:
    normalized = edition.strip().lower()
    prefix = "b" if normalized.startswith("b") else "j" if normalized.startswith("j") else normalized
    clean_version = (version or "").strip()
    if not clean_version:
        return "bedrock" if prefix == "b" else "java"
    if prefix in ("b", "j") and not clean_version.startswith(("b", "j")):
        return f"{prefix}{clean_version}"
    return clean_version


@dataclass(frozen=True)
class SeedConfig:
    seed: str
    edition: str = "bedrock"  # "bedrock" | "java"
    version: str = "26.70"
    api_url: str = DEFAULT_API_URL


@dataclass(frozen=True)
class StructureHit:
    name: str
    dimension: str
    x: int
    y: int
    z: int
    distance_chunks: float
    distance_blocks: float
    direction: str

    @property
    def distance(self) -> float:
        return self.distance_blocks


@dataclass(frozen=True)
class PinRecord:
    id: int
    guild_id: int
    name: str
    x: int
    y: int
    z: int
    note: str
    image_url: str
    icon_url: str
    channel_id: int | None
    message_id: int | None
    author_id: int
    created_at: float


class _TTLCache:
    def __init__(self, maxsize: int = 256, ttl_sec: float = 300.0) -> None:
        self.maxsize = maxsize
        self.ttl_sec = ttl_sec
        self._data: dict[tuple[Any, ...], tuple[float, Any]] = {}

    def get(self, key: tuple[Any, ...]) -> Any | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires_at, value = item
        if time.monotonic() >= expires_at:
            self._data.pop(key, None)
            return None
        return value

    def set(self, key: tuple[Any, ...], value: Any) -> None:
        if len(self._data) >= self.maxsize:
            oldest_key = next(iter(self._data))
            self._data.pop(oldest_key, None)
        self._data[key] = (time.monotonic() + self.ttl_sec, value)

    def clear(self) -> int:
        count = len(self._data)
        self._data.clear()
        return count

    @property
    def size(self) -> int:
        now = time.monotonic()
        expired = [k for k, (exp, _) in self._data.items() if now >= exp]
        for k in expired:
            self._data.pop(k, None)
        return len(self._data)


class PinsRepository:
    def __init__(self, db_path: str | Path = "data/seed_pins.sqlite3") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS pins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    x INTEGER NOT NULL,
                    y INTEGER NOT NULL,
                    z INTEGER NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    image_url TEXT NOT NULL DEFAULT '',
                    icon_url TEXT NOT NULL DEFAULT '',
                    channel_id INTEGER,
                    message_id INTEGER,
                    author_id INTEGER NOT NULL,
                    created_at REAL NOT NULL,
                    UNIQUE(guild_id, name)
                )
                """
            )
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(pins)").fetchall()
            }
            if "image_url" not in existing_cols:
                conn.execute("ALTER TABLE pins ADD COLUMN image_url TEXT NOT NULL DEFAULT ''")
            if "icon_url" not in existing_cols:
                conn.execute("ALTER TABLE pins ADD COLUMN icon_url TEXT NOT NULL DEFAULT ''")
            if "channel_id" not in existing_cols:
                conn.execute("ALTER TABLE pins ADD COLUMN channel_id INTEGER")
            if "message_id" not in existing_cols:
                conn.execute("ALTER TABLE pins ADD COLUMN message_id INTEGER")
            conn.commit()

    def upsert_pin(
        self,
        *,
        guild_id: int,
        name: str,
        x: int,
        y: int,
        z: int,
        note: str,
        author_id: int,
        image_url: str = "",
        icon_url: str = "",
        channel_id: int | None = None,
        message_id: int | None = None,
    ) -> None:
        clean_name = name.strip()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO pins (
                    guild_id, name, x, y, z, note, image_url, icon_url,
                    channel_id, message_id, author_id, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(guild_id, name) DO UPDATE SET
                    x = excluded.x,
                    y = excluded.y,
                    z = excluded.z,
                    note = excluded.note,
                    image_url = excluded.image_url,
                    icon_url = excluded.icon_url,
                    channel_id = excluded.channel_id,
                    message_id = excluded.message_id,
                    author_id = excluded.author_id,
                    created_at = excluded.created_at
                """,
                (
                    guild_id,
                    clean_name,
                    x,
                    y,
                    z,
                    note.strip(),
                    image_url.strip(),
                    icon_url.strip(),
                    channel_id,
                    message_id,
                    author_id,
                    time.time(),
                ),
            )
            conn.commit()

    def get_pin(self, guild_id: int, name: str) -> PinRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, guild_id, name, x, y, z, note, image_url, icon_url,
                       channel_id, message_id, author_id, created_at
                FROM pins
                WHERE guild_id = ? AND name = ?
                """,
                (guild_id, name.strip()),
            ).fetchone()
        return PinRecord(**dict(row)) if row else None

    def list_pins(self, guild_id: int) -> list[PinRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, guild_id, name, x, y, z, note, image_url, icon_url,
                       channel_id, message_id, author_id, created_at
                FROM pins
                WHERE guild_id = ?
                ORDER BY name COLLATE NOCASE ASC
                """,
                (guild_id,),
            ).fetchall()
        return [PinRecord(**dict(r)) for r in rows]

    def delete_pin(self, guild_id: int, name: str) -> PinRecord | None:
        pin = self.get_pin(guild_id, name)
        if pin is None:
            return None
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM pins WHERE guild_id = ? AND name = ?",
                (guild_id, name.strip()),
            )
            conn.commit()
        return pin


def cardinal_direction(dx: float, dz: float) -> str:
    if dx == 0 and dz == 0:
        return "ORIGEM"
    angle = (math.degrees(math.atan2(-dx, dz)) + 360.0) % 360.0
    dirs = ("S", "SO", "O", "NO", "N", "NE", "L", "SE")
    return dirs[int((angle + 22.5) // 45.0) % 8]


def convert_dimension(x: int, y: int, z: int, dimension: str) -> tuple[str, int, int, int]:
    dim = dimension.strip().lower()
    if dim in ("overworld", "ow", "mundo", "normal"):
        return ("nether", math.floor(x / 8), y, math.floor(z / 8))
    if dim in ("nether", "inferno"):
        return ("overworld", x * 8, y, z * 8)
    raise ValueError("Dimensao invalida. Use 'overworld' ou 'nether'.")


class SeedFinderService:
    def __init__(
        self,
        config: SeedConfig,
        *,
        max_concurrent: int = 2,
        min_interval_sec: float = 1.05,
        cache_ttl_sec: float = 300.0,
        db_path: str | Path = "data/seed_pins.sqlite3",
    ) -> None:
        self.config = config
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._rate_lock = asyncio.Lock()
        self._min_interval = min_interval_sec
        self._last_request = 0.0
        self._cache = _TTLCache(maxsize=512, ttl_sec=cache_ttl_sec)
        self.pins = PinsRepository(db_path=db_path)
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.config.api_url.rstrip("/"),
                timeout=15.0,
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()

    def clear_cache(self) -> int:
        return self._cache.clear()

    @property
    def cache_entries(self) -> int:
        return self._cache.size

    @property
    def mc_param(self) -> str:
        return _to_mc_param(self.config.edition, self.config.version)

    async def _request_raw(
        self,
        path: str,
        params: dict[str, Any],
        *,
        expect_json: bool = True,
        use_cache: bool = True,
    ) -> Any:
        kind = "json" if expect_json else "text"
        cache_key = (
            self.config.seed,
            self.mc_param,
            path,
            kind,
            tuple(sorted(params.items())),
        )
        if use_cache:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return cached

        async with self._semaphore:
            client = await self._get_client()

            for attempt in range(2):
                async with self._rate_lock:
                    elapsed = time.monotonic() - self._last_request
                    if elapsed < self._min_interval:
                        await asyncio.sleep(self._min_interval - elapsed)
                    self._last_request = time.monotonic()

                resp = await client.get(path, params=params)
                if resp.status_code == 429 and attempt == 0:
                    retry_header = resp.headers.get("Retry-After")
                    wait_sec = float(retry_header) if retry_header and retry_header.isdigit() else 2.0
                    await asyncio.sleep(min(wait_sec, 10.0))
                    continue

                if resp.status_code in (400, 429, 503) or resp.is_error:
                    retry_after = (
                        float(resp.headers["Retry-After"])
                        if resp.headers.get("Retry-After", "").isdigit()
                        else None
                    )
                    detail = resp.text.strip()[:200] or f"HTTP {resp.status_code}"
                    raise SeedFinderAPIError(resp.status_code, detail, retry_after=retry_after)

                payload: Any = resp.json() if expect_json else resp.text.strip()
                if use_cache:
                    self._cache.set(cache_key, payload)
                return payload

        raise SeedFinderAPIError(429, "Limite de requisicoes excedido no MineSeedFinder.")

    async def _request_json(
        self, path: str, params: dict[str, Any], *, use_cache: bool = True
    ) -> Any:
        return await self._request_raw(path, params, expect_json=True, use_cache=use_cache)

    async def _request_text(
        self, path: str, params: dict[str, Any], *, use_cache: bool = True
    ) -> str:
        raw = await self._request_raw(path, params, expect_json=False, use_cache=use_cache)
        return raw if isinstance(raw, str) else str(raw)

    async def _fetch_biome_tile(self, x: int, z: int, size: int) -> list[str]:
        params: dict[str, Any] = {
            "seed": self.config.seed,
            "mc": "java" if self.config.edition.strip().lower().startswith("j") else "bedrock",
            "x": x,
            "z": z,
            "size": size,
            "scale": BIOME_SCALE,
            "outputformat": "json",
        }
        version = (self.config.version or "").strip()
        if params["mc"] == "bedrock" and version == "26.7":
            version = "26.70"
        if version:
            params["version"] = version

        try:
            raw = await self._request_json("/GetBiomes", params)
        except SeedFinderAPIError as exc:
            if exc.status_code != 400 or "version" not in str(exc) or "version" not in params:
                raise
            params.pop("version")
            raw = await self._request_json("/GetBiomes", params)

        if not isinstance(raw, list) or not raw or not all(isinstance(row, str) for row in raw):
            raise RuntimeError("Resposta inesperada de /GetBiomes.")
        return raw

    async def sample_biomes_grid(
        self, center_x: int, center_z: int, radius: int, *, step: int = BIOME_SCALE
    ) -> list[Any]:
        """Amostra a área retangular do mapa. `step` é mantido só por compatibilidade."""
        from services.overworld_map import MAP_HEIGHT, MAP_WIDTH, BiomeSample

        half_h = radius
        half_w = math.ceil(radius * MAP_WIDTH / MAP_HEIGHT)

        samples: list[BiomeSample] = []
        last_error: SeedFinderAPIError | None = None

        for size in BIOME_TILE_SIZES:
            span = size * BIOME_SCALE
            cols = math.ceil(2 * half_w / span)
            rows = math.ceil(2 * half_h / span)
            if cols * rows > BIOME_MAX_TILES:
                raise ValueError("Raio grande demais para gerar o mapa de biomas.")

            start_x = center_x - cols * span // 2
            start_z = center_z - rows * span // 2
            samples = []
            try:
                for row in range(rows):
                    for col in range(cols):
                        tile_x = start_x + col * span + span // 2
                        tile_z = start_z + row * span + span // 2
                        grid = await self._fetch_biome_tile(tile_x, tile_z, size)
                        if len(grid) != size:
                            raise SeedFinderAPIError(400, "size limitado pelo servidor")
                        for zi, line in enumerate(grid):
                            wz = tile_z + (zi - size // 2) * BIOME_SCALE
                            if abs(wz - center_z) > half_h + BIOME_SCALE:
                                continue
                            for xi, char in enumerate(line):
                                wx = tile_x + (xi - size // 2) * BIOME_SCALE
                                if abs(wx - center_x) > half_w + BIOME_SCALE:
                                    continue
                                biome = BIOME_CHARS.get(char, "unknown")
                                samples.append(BiomeSample(x=wx, z=wz, biome=biome))
                return samples
            except SeedFinderAPIError as exc:
                if exc.status_code != 400 or "size" not in str(exc):
                    raise
                last_error = exc

        raise RuntimeError(f"Falha ao amostrar biomas: {last_error}")

    async def check_status(self) -> dict[str, Any]:
        raw = await self._request_json("/status", {}, use_cache=False)
        return raw if isinstance(raw, dict) else {"raw": raw}

    def _normalize_hits(
        self,
        raw: Any,
        origin_x: int,
        origin_z: int,
        *,
        structure_filter: str | None = None,
        default_dim: str = "overworld",
    ) -> list[StructureHit]:
        items = raw.get("results", raw) if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            return []

        wanted = structure_filter.strip().lower() if structure_filter else None
        hits: list[StructureHit] = []

        for item in items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("structure") or item.get("name") or item.get("type") or "unknown")
            if wanted and wanted not in name.lower():
                continue

            dim = str(item.get("dimension") or default_dim)
            x = int(item.get("x", 0))
            y = int(item.get("y", 64))
            z = int(item.get("z", 0))
            dx = x - origin_x
            dz = z - origin_z
            dist_blocks = math.hypot(dx, dz)

            raw_dist = item.get("distance")
            if raw_dist is not None:
                dist_chunks = float(raw_dist)
                dist_blocks = dist_chunks * 16.0
            else:
                dist_chunks = dist_blocks / 16.0

            hits.append(
                StructureHit(
                    name=name,
                    dimension=dim,
                    x=x,
                    y=y,
                    z=z,
                    distance_chunks=dist_chunks,
                    distance_blocks=dist_blocks,
                    direction=cardinal_direction(dx, dz),
                )
            )

        hits.sort(key=lambda h: h.distance_blocks)
        return hits

    async def find_structures(
        self, structure: str, x: int, y: int, z: int, radius: int | None = None
    ) -> list[StructureHit]:
        params: dict[str, Any] = {
            "seed": self.config.seed,
            "mc": self.mc_param,
            "x": x,
            "z": z,
        }
        if radius is not None:
            params["radius"] = max(1, math.ceil(radius / 16))

        raw = await self._request_json("/GetStructures", params)
        return self._normalize_hits(raw, x, z, structure_filter=structure)

    async def scan_area(
        self, x: int, z: int, radius: int = 1024, types: str | None = None
    ) -> list[StructureHit]:
        params: dict[str, Any] = {
            "seed": self.config.seed,
            "mc": self.mc_param,
            "x": x,
            "z": z,
            "radius": max(1, math.ceil(radius / 16)),
        }
        if types:
            params["types"] = types.strip().lower()

        raw = await self._request_json("/GetStructures", params)
        return self._normalize_hits(raw, x, z)

    async def route_structures(
        self, x: int, z: int, structures: list[str]
    ) -> list[StructureHit]:
        cur_x, cur_z = x, z
        ordered: list[StructureHit] = []
        remaining = [s.strip().lower() for s in structures if s.strip()]

        while remaining:
            best_hit: StructureHit | None = None
            best_name: str | None = None

            for name in remaining:
                hits = await self.find_structures(name, cur_x, 64, cur_z)
                if not hits:
                    continue
                candidate = hits[0]
                if best_hit is None or candidate.distance_blocks < best_hit.distance_blocks:
                    best_hit = candidate
                    best_name = name

            if best_hit is None or best_name is None:
                break

            ordered.append(best_hit)
            remaining.remove(best_name)
            cur_x, cur_z = best_hit.x, best_hit.z

        return ordered