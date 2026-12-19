from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import httpx

BASE_URL = "https://deckofcardsapi.com/api/deck"

TRUCO_RANKS = ("4", "5", "6", "7", "Q", "J", "K", "A", "2", "3")
TRUCO_SUITS = ("S", "D", "C", "H")  # Espadas, Ouros, Paus, Copas

SUIT_NAMES_PT = {
    "SPADES": "Espadas",
    "DIAMONDS": "Ouros",
    "CLUBS": "Paus",
    "HEARTS": "Copas",
}

VALUE_NAMES_PT = {
    "ACE": "As",
    "JACK": "Valete",
    "QUEEN": "Dama",
    "KING": "Rei",
}

RANK_ORDER = ("4", "5", "6", "7", "Q", "J", "K", "A", "2", "3")
RANK_STRENGTH = {rank: idx for idx, rank in enumerate(RANK_ORDER)}

# Ordem de naipe pedida: Paus > Copas > Espadas > Ouros
SUIT_STRENGTH = {
    "DIAMONDS": 0,
    "SPADES": 1,
    "HEARTS": 2,
    "CLUBS": 3,
}

TRUCO_ESCALA = (1, 3, 6, 9, 12)

API_VALUE_TO_RANK = {
    "4": "4",
    "5": "5",
    "6": "6",
    "7": "7",
    "QUEEN": "Q",
    "JACK": "J",
    "KING": "K",
    "ACE": "A",
    "2": "2",
    "3": "3",
}

@dataclass(frozen=True)
class TrucoCard:
    code: str
    value: str
    suit: str
    image_png: str

    @property
    def label(self) -> str:
        val = VALUE_NAMES_PT.get(self.value, self.value)
        naipe = SUIT_NAMES_PT.get(self.suit, self.suit)
        return f"{val} de {naipe}"


@dataclass
class TrucoDeckSession:
    deck_id: str
    remaining: int
    hands: dict[int, list[TrucoCard]] = field(default_factory=dict)
    vira: TrucoCard | None = None
    first_player_index: int = 0

class TrucoActionError(Exception):
    """Erro de regra/turno durante a partida."""

def build_truco_cards_param() -> str:
    return ",".join(f"{rank}{suit}" for rank in TRUCO_RANKS for suit in TRUCO_SUITS)


class TrucoDeckService:
    def __init__(self, timeout: float = 15.0):
        self._timeout = timeout

    async def create_partial_deck(self) -> tuple[str, int]:
        params = {
            "cards": build_truco_cards_param(),
            "jokers_enabled": "false",
        }
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=self._timeout) as client:
            resp = await client.get("/new/shuffle/", params=params)
            resp.raise_for_status()
            data = resp.json()
            if not data.get("success"):
                raise RuntimeError("Falha ao criar o baralho parcial na API.")
            return data["deck_id"], int(data.get("remaining", 40))

    async def shuffle_deck(self, deck_id: str) -> int:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=self._timeout) as client:
            resp = await client.get(f"/{deck_id}/shuffle/")
            resp.raise_for_status()
            data = resp.json()
            if not data.get("success"):
                raise RuntimeError("Falha ao embaralhar o baralho na API.")
            return int(data.get("remaining", 0))

    async def draw_one(self, deck_id: str) -> tuple[TrucoCard, int]:
        async with httpx.AsyncClient(base_url=BASE_URL, timeout=self._timeout) as client:
            resp = await client.get(f"/{deck_id}/draw/", params={"count": 1})
            resp.raise_for_status()
            data = resp.json()
            cards = data.get("cards") or []
            if not data.get("success") or not cards:
                raise RuntimeError("Falha ao sacar carta da API.")
            raw = cards[0]
            card = TrucoCard(
                code=raw["code"],
                value=raw["value"],
                suit=raw["suit"],
                image_png=raw["images"]["png"],
            )
            return card, int(data.get("remaining", 0))

    async def deal_sequential(
        self, deck_id: str, player_ids: list[int]
    ) -> tuple[dict[int, list[TrucoCard]], TrucoCard, int, int]:
        hands: dict[int, list[TrucoCard]] = {pid: [] for pid in player_ids}
        remaining = 0
        last_receiver_index = 0

        # 3 rodadas distribuindo 1 carta por vez para cada jogador em ordem
        for _ in range(3):
            for idx, pid in enumerate(player_ids):
                card, remaining = await self.draw_one(deck_id)
                hands[pid].append(card)
                last_receiver_index = idx

        # Carta extra para a vira / manilha da mesa
        vira, remaining = await self.draw_one(deck_id)

        # Quem recebeu por ultimo joga por ultimo; o proximo comeca
        first_player_index = (last_receiver_index + 1) % len(player_ids)
        return hands, vira, first_player_index, remaining

class TrucoPhase(str, Enum):
    PLAYING = "playing"
    PENDING_TRUCO = "pending_truco"
    FINISHED = "finished"


@dataclass
class PlayedCard:
    player_id: int
    player_name: str
    card: TrucoCard | None  # None quando escondida/virada no baralho
    face_down: bool = False


@dataclass
class RoundResult:
    round_number: int
    winner_team: int | None  # 0, 1 ou None (empate / cango)
    winner_player_id: int | None
    winner_name: str
    reason: str
    hand_finished: bool = False
    match_finished: bool = False
    awarded_points: int = 0
    scores: tuple[int, int] = (0, 0)


@dataclass
class TrucoEngine:
    player_ids: list[int]
    player_names: dict[int, str]
    vira: TrucoCard
    hands: dict[int, list[TrucoCard]]
    first_player_index: int = 0

    scores: list[int] = field(default_factory=lambda: [0, 0])
    round_number: int = 1
    round_wins: list[int] = field(default_factory=lambda: [0, 0])
    round_history: list[str] = field(default_factory=list)

    hand_value: int = 1
    pending_value: int | None = None
    truco_caller_team: int | None = None
    truco_responder_team: int | None = None
    phase: TrucoPhase = TrucoPhase.PLAYING

    turn_index: int = field(init=False)
    table: list[PlayedCard] = field(default_factory=list)
    winner_team: int | None = None

    def __post_init__(self) -> None:
        if len(self.player_ids) not in (2, 4):
            raise ValueError("Truco exige 2 ou 4 jogadores.")
        self.turn_index = self.first_player_index % len(self.player_ids)

    @property
    def is_x1(self) -> bool:
        return len(self.player_ids) == 2

    @property
    def current_player_id(self) -> int:
        return self.player_ids[self.turn_index % len(self.player_ids)]

    def team_of(self, player_id: int) -> int:
        idx = self.player_ids.index(player_id)
        return 0 if self.is_x1 and idx == 0 else (1 if self.is_x1 else idx % 2)

    @property
    def manilha_rank(self) -> str:
        vira_rank = API_VALUE_TO_RANK[self.vira.value]
        return RANK_ORDER[(RANK_STRENGTH[vira_rank] + 1) % len(RANK_ORDER)]

    def card_power(self, card: TrucoCard) -> tuple[int, int]:
        rank = API_VALUE_TO_RANK[card.value]
        if rank == self.manilha_rank:
            return (1, SUIT_STRENGTH.get(card.suit, 0))
        return (0, RANK_STRENGTH[rank])

    def can_call_truco(self, player_id: int) -> bool:
        if self.phase != TrucoPhase.PLAYING or self.round_number < 2:
            return False
        if player_id != self.current_player_id:
            return False
        return self.next_truco_value() is not None

    def next_truco_value(self) -> int | None:
        if self.hand_value == 1:
            return 3
        if self.hand_value < 12:
            return self.hand_value + 3
        return None

    def call_truco(self, player_id: int) -> int:
        if not self.can_call_truco(player_id):
            raise TrucoActionError("Pedido de truco indisponivel nesta rodada/turno.")
        next_val = self.next_truco_value()
        assert next_val is not None
        caller_team = self.team_of(player_id)
        self.pending_value = next_val
        self.truco_caller_team = caller_team
        self.truco_responder_team = 1 - caller_team
        self.phase = TrucoPhase.PENDING_TRUCO
        return next_val

    def respond_truco(self, player_id: int, accept: bool) -> RoundResult | None:
        if self.phase != TrucoPhase.PENDING_TRUCO:
            raise TrucoActionError("Nao ha pedido de truco pendente.")
        if self.team_of(player_id) != self.truco_responder_team:
            raise TrucoActionError("Apenas o adversario pode responder ao truco.")

        if accept:
            assert self.pending_value is not None
            self.hand_value = self.pending_value
            self.pending_value = None
            self.truco_responder_team = None
            self.phase = TrucoPhase.PLAYING
            return None

        # Correu: quem pediu leva o valor atual da mao
        assert self.truco_caller_team is not None
        winner_team = self.truco_caller_team
        pts = self.hand_value
        self.scores[winner_team] += pts
        self.phase = TrucoPhase.FINISHED if self.scores[winner_team] >= 12 else TrucoPhase.PLAYING
        self.winner_team = winner_team if self.phase == TrucoPhase.FINISHED else None
        return RoundResult(
            round_number=self.round_number,
            winner_team=winner_team,
            winner_player_id=None,
            winner_name=self._team_label(winner_team),
            reason="adversario correu",
            hand_finished=True,
            match_finished=self.phase == TrucoPhase.FINISHED,
            awarded_points=pts,
            scores=(self.scores[0], self.scores[1]),
        )

    def play_card(
        self, player_id: int, card_code: str, *, face_down: bool = False
    ) -> tuple[PlayedCard, RoundResult | None]:
        if self.phase != TrucoPhase.PLAYING:
            raise TrucoActionError("Resolva o pedido de truco antes de jogar.")
        if player_id != self.current_player_id:
            raise TrucoActionError("Nao e o seu turno.")
        if face_down and self.round_number == 1:
            raise TrucoActionError("Na 1a rodada e obrigatorio jogar uma carta aberta.")

        hand = self.hands.get(player_id, [])
        chosen = next((c for c in hand if c.code == card_code), None)
        if chosen is None:
            raise TrucoActionError("Carta nao encontrada na sua mao.")

        hand.remove(chosen)
        played = PlayedCard(
            player_id=player_id,
            player_name=self.player_names[player_id],
            card=None if face_down else chosen,
            face_down=face_down,
        )
        self.table.append(played)

        if len(self.table) < len(self.player_ids):
            self.turn_index = (self.turn_index + 1) % len(self.player_ids)
            return played, None

        result = self._resolve_round()
        return played, result

    def _resolve_round(self) -> RoundResult:
        best_power: tuple[int, int] | None = None
        best_plays: list[PlayedCard] = []

        for play in self.table:
            if play.face_down or play.card is None:
                continue
            power = self.card_power(play.card)
            if best_power is None or power > best_power:
                best_power = power
                best_plays = [play]
            elif power == best_power:
                best_plays.append(play)

        played_round = self.round_number
        if not best_plays:
            winner_team = None
            winner_pid = None
            winner_name = "Empate"
            reason = "cartas escondidas"
        else:
            teams_tied = {self.team_of(p.player_id) for p in best_plays}
            if len(teams_tied) == 1:
                winner_team = next(iter(teams_tied))
                winner_play = best_plays[0]
                winner_pid = winner_play.player_id
                winner_name = winner_play.player_name
                reason = f"maior carta ({winner_play.card.label})" if winner_play.card else "vitoria"
                self.round_wins[winner_team] += 1
                self.turn_index = self.player_ids.index(winner_pid)
            else:
                # Empate (cango): na 1a rodada, quem fez a 2a vence; se nao, segue turno
                winner_team = None
                winner_pid = None
                winner_name = "Empate"
                reason = "empate na rodada"

        hand_finished = False
        awarded = 0
        if winner_team is not None and self.round_wins[winner_team] >= 2:
            hand_finished = True
            awarded = self.hand_value
            self.scores[winner_team] += awarded
        elif played_round >= 3:
            hand_finished = True
            if self.round_wins[0] > self.round_wins[1]:
                winner_team = 0
            elif self.round_wins[1] > self.round_wins[0]:
                winner_team = 1
            if winner_team is not None:
                awarded = self.hand_value
                self.scores[winner_team] += awarded

        match_finished = False
        if hand_finished and winner_team is not None and self.scores[winner_team] >= 12:
            match_finished = True
            self.winner_team = winner_team
            self.phase = TrucoPhase.FINISHED

        label = winner_name if self.is_x1 or winner_team is None else self._team_label(winner_team)
        self.round_history.append(
            f"{played_round}a rodada: {label} ({reason}) | Placar: {self.scores[0]}/{self.scores[1]}"
        )

        # Limpa a mesa para a proxima rodada
        self.table.clear()
        if not hand_finished:
            self.round_number += 1
        else:
            self.phase = TrucoPhase.FINISHED if match_finished else TrucoPhase.PLAYING

        return RoundResult(
            round_number=played_round,
            winner_team=winner_team,
            winner_player_id=winner_pid,
            winner_name=label,
            reason=reason,
            hand_finished=hand_finished,
            match_finished=match_finished,
            awarded_points=awarded,
            scores=(self.scores[0], self.scores[1]),
        )

    def start_next_hand(
        self, new_vira: TrucoCard, new_hands: dict[int, list[TrucoCard]], next_first_idx: int
    ) -> None:
        self.vira = new_vira
        self.hands = new_hands
        self.first_player_index = next_first_idx
        self.turn_index = next_first_idx
        self.round_number = 1
        self.round_wins = [0, 0]
        self.hand_value = 1
        self.pending_value = None
        self.truco_caller_team = None
        self.truco_responder_team = None
        self.phase = TrucoPhase.PLAYING
        self.table.clear()

    def _team_label(self, team: int) -> str:
        if self.is_x1:
            return self.player_names[self.player_ids[team]]
        return "Nos" if team == 0 else "Eles"