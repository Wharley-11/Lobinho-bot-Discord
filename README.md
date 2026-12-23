# Lobinho Bot
Guia de comandos do bot da alcateia.

## Como usar
- Comandos de texto começam com `!` (exemplo: `!pokemon`). Muitos também funcionam como comando de barra, digitando `/` e escolhendo o comando no menu.
- Cada comando indica em qual **canal** pode ser usado. Quando não há restrição, vale qualquer canal de texto.
- Alguns comandos abrem **botões, menus ou janelas** para facilitar o uso. Essa interface aparece em cada comando como **GUI**.
- Nos exemplos, nomes com espaço vão entre aspas.

## Índice
- **Servidor Minecraft:** `start_server`, `invite_server`, `dell_server`, `status_server`, `painel`
- **Minecraft:** `minecraft`
- **Busca de estruturas:** `find_structures`, `scan_area`, `route_structures`
- **Utilitários do mundo:** `nether_link`, `seed_info`, `cache_clean`
- **Marcadores:** `pin_coord`, `pins`
- **Truco:** `truco`, `truco_start`
- **Voz e IA:** `falar`, `saircall`, `ia`, `limparia`, `invite_ia`
- **Boas-vindas:** `verify_newmembers`
- **Curiosidades:** `pokemon`

## Servidor Minecraft

### `start_server`
Liga o servidor de Minecraft e convida o jogador informado.
- **Canal:** qualquer canal de texto
- **Exemplo:** `/start_server nome: TaubeG`
- **GUI:** não possui. No `/painel`, o botão **Iniciar** faz o mesmo

### `invite_server`
Convida um jogador quando o servidor já está aberto. O andamento do convite chega por mensagem privada.
- **Canal:** qualquer canal de texto
- **Exemplo:** `!invite_server TaubeG`
- **GUI:** se a tela do jogo não for encontrada, aparecem os botões **Tentar novamente** e **Cancelar**. No `/painel`, o botão **Convidar** faz o mesmo

### `dell_server`
Desliga o servidor.
- **Canal:** qualquer canal de texto
- **Permissão:** Administrador
- **Exemplo:** `/dell_server`
- **GUI:** não possui. No `/painel`, o botão **Desligar** faz o mesmo, pedindo confirmação

### `status_server`
Mostra se o servidor está ligado.
- **Canal:** qualquer canal de texto
- **Exemplo:** `/status_server`
- **GUI:** não possui. No `/painel`, o botão **Status** faz o mesmo

### `painel`
Abre o painel de controle do servidor.
- **Canal:** qualquer canal de texto
- **Exemplo:** `/painel`
- **GUI:** este é o comando da GUI, com os botões **Iniciar**, **Convidar**, **Status** e **Desligar**. O painel continua funcionando mesmo depois que o bot é reiniciado

## Minecraft

### `minecraft`
Abre o hub com todas as ferramentas de exploração e o acesso ao painel do servidor.
- **Canal:** qualquer canal de texto
- **Exemplo:** `/minecraft`
- **GUI:** este é o comando da GUI, com os botões **Buscar estrutura**, **Escanear área**, **Nether Link**, **Marcadores**, **Seed / Cache** e **Server**. Os três primeiros abrem uma janela para preencher os dados. **Server** abre o painel do servidor, com botão para voltar ao hub

## Busca de estruturas
-# Todas as buscas usam a seed padrão do servidor

### `find_structures`
Encontra a estrutura mais próxima de uma coordenada. Ao digitar o nome da estrutura, o bot sugere as opções.
- **Canal:** qualquer canal de texto
- **Exemplo:** `/find_structures estrutura: village x: 100 y: 64 z: -200 raio: 512`
- **GUI:** resultados em páginas, com botões **Anterior** e **Próxima**. Também disponível no botão **Buscar estrutura** do `/minecraft`

### `scan_area`
Lista as estruturas ao redor de uma coordenada. O raio padrão é 1024 blocos.
- **Canal:** qualquer canal de texto
- **Exemplo:** `!scan_area 0 0 1024`
- **GUI:** resultados em páginas, com **Anterior** e **Próxima**, e o botão **Criar expedição**, que abre uma thread com a lista de estruturas para marcar. Também disponível no botão **Escanear área** do `/minecraft`

### `route_structures`
Organiza uma lista de estruturas na ordem que exige o menor deslocamento, a partir de uma coordenada inicial.
- **Canal:** qualquer canal de texto
- **Exemplo:** `!route_structures 0 0 village,ancient_city,stronghold`
- **GUI:** resultados em páginas, com **Anterior** e **Próxima**

## Utilitários do mundo

### `nether_link`
Converte coordenadas entre Overworld e Nether, na proporção 8 para 1.
- **Canal:** qualquer canal de texto
- **Exemplo:** `/nether_link x: 800 y: 64 z: -400 dimensao: overworld`
- **GUI:** botão **Alternar dimensão** para ver a conversão no sentido contrário. Também disponível no botão **Nether Link** do `/minecraft`

### `seed_info`
Mostra a seed padrão em uso, a edição e a versão do jogo.
- **Canal:** qualquer canal de texto
- **Exemplo:** `/seed_info`
- **GUI:** não possui. Também disponível no botão **Seed / Cache** do `/minecraft`

### `cache_clean`
Apaga as consultas guardadas recentemente, forçando novas buscas nas próximas vezes.
- **Canal:** qualquer canal de texto
- **Permissão:** Gerenciar Servidor
- **Exemplo:** `/cache_clean`
- **GUI:** botões **Confirmar limpeza** e **Cancelar**

## Marcadores
-# O comando serve em qualquer canal de texto, e sua resposta sempre será em `pins`

### `pin_coord`
Salva uma coordenada para todos e a publica em `pins`. Se já existir um marcador com o mesmo nome, ele é substituído. Aceita uma nota e uma imagem.
- **Canal:** qualquer canal de texto (a publicação vai para `pins`)
- **Exemplo:** `!pin_coord "Base Principal" 120 64 -300 "Entrada norte"`
- **GUI:** não possui. No `/pins`, o botão **Criar pin** faz o mesmo; porém, caso queira fazer upload de uma imagem, deve utilizar o comando `pin_coord` para anexar uma imagem.

### `pins`
Abre a lista de marcadores salvos no servidor.
- **Canal:** qualquer canal de texto
- **Exemplo:** `/pins`
- **GUI:** este é o comando da GUI, com os botões **Anterior**, **Próxima** e **Criar pin** (abre uma janela para preencher), além de um menu para deletar. Só o autor do marcador ou um Administrador pode deletá-lo. Também disponível no botão **Marcadores** do `/minecraft`

## Truco
-# Canal: `jogos`

### `truco`
Entra na fila da mesa. Com 4 jogadores a partida inicia em duplas. A fila fecha após 60 segundos sem novas entradas.
- **Canal:** `jogos`
- **Exemplo:** `/truco`
- **GUI:** sim. Na fila: **Entrar**, **Sair**, **Iniciar X1** e **Cancelar**. Durante a partida: **Ver mão**, **Truco** (que evolui para Seis, Nove e Doze), **Aceitar**, **Correr**, **Encerrar** e menus para jogar ou esconder uma carta

### `truco_start`
Começa a partida na hora. Funciona com 2 jogadores na fila (um contra um) ou 4 (duplas), e só quem está na fila pode usar.
- **Canal:** `TRUCO_CHANNEL_ID`
- **Exemplo:** `!truco_start`
- **GUI:** abre a mesa de jogo. Na fila, o botão **Iniciar X1** faz o mesmo para 2 jogadores

## Voz e IA
-# Canal: `comandos` | Usados apenas com `!` | Sem GUI

### `falar`
O bot fala a frase informada, em voz alta, na call geral (`geral`).
- **Canal:** `geral`
- **Exemplo:** `!falar Boa noite, alcateia`

### `saircall`
Tira o bot da call.
- **Canal:** `VOICE_CHANNEL_ID`
- **Exemplo:** `!saircall`

### `ia`
Faz uma pergunta ao Lobinho e ouve a resposta por voz, no canal de voz em que você está. O bot lembra das últimas conversas. É preciso esperar 4 segundos entre uma pergunta e outra.
- **Canal:** `VOICE_CHANNEL_ID`
- **Exemplo:** `!ia O que é uma atlética?`

### `limparia`
Apaga a memória da conversa com o Lobinho.
- **Canal:** `VOICE_CHANNEL_ID`
- **Exemplo:** `!limparia`

### `invite_ia`
Chama o bot para o canal de voz em que você está, para conversar por voz. Você precisa estar em um canal de voz.
- **Canal:** `VOICE_CHANNEL_ID`
- **Exemplo:** `!invite_ia`

## Boas-vindas

### `verify_newmembers`
Confere quem ainda não recebeu a mensagem de boas-vindas e envia a mensagem para esses membros em `WELCOME_CHANNEL_ID`. Só pode ser usado uma vez a cada 30 segundos.
- **Canal:** qualquer canal de texto
- **Permissão:** Administrador
- **Exemplo:** `!verify_newmembers`
- **GUI:** não possui

## Curiosidades

### `pokemon`
Conta uma curiosidade aleatória sobre Pokémon, em português. Também responde por `!poke` e `!curios`.
- **Canal:** qualquer canal de texto
- **Exemplo:** `!pokemon`
- **GUI:** não possui