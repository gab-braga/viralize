"""Registro das ferramentas da suíte. Cada nova ferramenta entra aqui e ganha seu pacote."""

TOOLS = [
    {
        "slug": "downloader",
        "name": "Downloader",
        "description": "Baixe vídeos do YouTube em várias qualidades, só o áudio, ou apenas um trecho.",
        "url": "/downloader",
        "icon": "download",
        "available": True,
    },
    {
        "slug": "shorts",
        "name": "Cortes para Shorts",
        "description": "A IA encontra os melhores trechos de um vídeo e gera cortes prontos para Shorts.",
        "url": "/shorts",
        "icon": "scissors",
        "available": True,
    },
    {
        "slug": "caption",
        "name": "Título e Legenda",
        "description": "Envie um vídeo pronto (até 3 min) e a IA cria títulos e legenda para viralizar no Shorts.",
        "url": "/legenda",
        "icon": "text",
        "available": True,
    },
]
