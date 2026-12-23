"""TEMPORÁRIO: roda o notebook dentro da imagem Docker oficial do Colab ou do Kaggle.

Não altera o notebook: só muda parâmetros do formulário e insere células de teste.
"""

import base64, io, json, os, sys, time, traceback
from pathlib import Path

import nbformat
from nbclient import NotebookClient
from nbclient.exceptions import CellExecutionError

origem, saida, parametros = sys.argv[1], Path(sys.argv[2]), json.loads(sys.argv[3])
nb = nbformat.read(origem, 4)


def codigo(texto):
    return nbformat.v4.new_code_cell(texto)


# Fora do site do Colab não existe a janela que entrega os segredos: a leitura ficaria esperando para sempre.
SEM_JANELA = """
import os
if "COLAB_RELEASE_TAG" in os.environ and "KAGGLE_KERNEL_RUN_TYPE" not in os.environ:
    from google.colab import userdata
    def _sem_segredo(nome):
        raise userdata.SecretNotFoundError(nome)
    userdata.get = _sem_segredo
    print("[teste] userdata real carregado; leitura de segredos substituída")
import sys, platform
print("[teste] python", platform.python_version(), sys.executable)
"""
LLM_REAL = """
i = conectar("ollama-local", {"allowNoCredential": True, "providerSpecificData": {"baseUrl": "http://127.0.0.1:11434/v1"}}) \\
    if not painel.get(f"{OMNI_URL}/api/providers", params={"provider": "ollama-local"}, timeout=60).json()["connections"] else None
print("[teste] LLM local:", "conectado agora" if i else "veio do backup", "| ativos:", provedores_ativos())
"""
VERSOES = """
import importlib.metadata as m
print("[teste] torch", m.version("torch"), "| numpy", m.version("numpy"), "| transformers", m.version("transformers"))
print("[teste] travas:", arquivo_travas.read_text().split())
print("[teste] modelo:", destino.stat().st_size, "bytes, sha256", hashlib.sha256(destino.read_bytes()).hexdigest() == modelo["sha256"])
"""
TUNEL = """
import urllib.parse
for tentativa in range(30):
    try:
        r = requests.get(f"{url}/v1/models", timeout=20)
        if r.status_code < 500: break
        print("[teste] tentativa", tentativa, r.status_code)
    except requests.RequestException as e:
        print("[teste] tentativa", tentativa, type(e).__name__)
    time.sleep(4)
print("[teste] host:", ".".join(urllib.parse.urlparse(url).hostname.split(".")[-2:]))
corpo = {"model": MODELO_CHAT, "messages": [{"role": "user", "content": "Diga apenas: ok"}], "stream": False}
r = requests.post(f"{url}/v1/chat/completions", json=corpo, timeout=120); print("[teste] túnel sem chave:", r.status_code)
r = requests.post(f"{url}/v1/chat/completions", json=corpo, headers=CABECALHO, timeout=120)
print("[teste] túnel com chave:", r.status_code, repr(r.json()["choices"][0]["message"]["content"][:80]) if r.ok else r.text[:300])
r = requests.get(f"{url}/api/providers", timeout=60); print("[teste] túnel, rota do painel sem login:", r.status_code)
"""

celulas = [codigo(SEM_JANELA)]
for celula in nb.cells:
    if celula.cell_type != "code":
        continue
    linhas = celula.source.split("\n")
    for nome, valor in parametros.items():
        linhas = [f"{nome} = {valor!r}" if l.startswith(nome + " = ") and "#@param" in l else l for l in linhas]
    celula.source = "\n".join(linhas)
    celulas.append(celula)
    if celula.source.startswith("def conectar"):
        celulas.append(codigo(LLM_REAL))
    if celula.source.startswith("if RODAR_COMFYUI:\n    modelo"):
        celulas.append(codigo(VERSOES))
    if celula.source.startswith('ACESSO = "') or celula.source.startswith("ACESSO = '"):
        celulas.append(codigo(TUNEL))
encerrar = codigo(nb.cells[-1].source.replace("PARAR_TUDO = False", "PARAR_TUDO = True"))
celulas.append(encerrar)
nb.cells = celulas

inicio = {}
duracao = {}
cliente = NotebookClient(
    nb,
    timeout=2400,
    kernel_name="python3",
    on_cell_start=lambda cell, cell_index: inicio.__setitem__(cell_index, time.time()),
    on_cell_executed=lambda cell, cell_index, execute_reply: duracao.__setitem__(cell_index, time.time() - inicio[cell_index]),
)
falhou = False
try:
    cliente.execute()
except CellExecutionError:
    falhou = True
except Exception:
    falhou = True
    traceback.print_exc()

saida.mkdir(parents=True, exist_ok=True)
nbformat.write(nb, saida / "executado.ipynb")
linhas = []
imagem = None
for i, celula in enumerate(nb.cells):
    segundos = duracao.get(i)
    linhas.append(f"[{i}] {celula.source.strip().splitlines()[0][:50]!r} {'' if segundos is None else f'{segundos:.0f}s'}")
    for o in celula.get("outputs", []):
        if o.output_type == "stream":
            linhas.append("    " + o.text.strip()[:1800].replace("\n", "\n    "))
        elif o.output_type == "error":
            linhas.append(f"    ERRO {o.ename}: {o.evalue[:3500]}")
        elif "image/png" in o.data:
            imagem = o.data["image/png"]
            linhas.append(f"    [imagem png, {len(imagem) * 3 // 4} bytes]")
if falhou:
    for log in ("comfyui.log", "omniroute.log"):
        caminho = Path("/tmp/omniroute-lab/logs") / log
        if caminho.exists():
            linhas.append(f"--- fim de {log}\n" + "\n".join(caminho.read_text(errors="replace").splitlines()[-40:])[-4000:])
relatorio = "\n".join(linhas)
print(relatorio)


def anotar(titulo, texto, nivel="notice"):
    # Pelas anotações o resultado pode ser lido na API do GitHub.
    texto = texto.replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::{nivel} title={titulo}::{texto}", flush=True)


# O GitHub corta cada anotação em 4096 caracteres e aceita 10 por etapa.
def anotar_em_partes(titulo, texto, maximo):
    for n, i in enumerate(range(0, min(len(texto), 3900 * maximo), 3900)):
        anotar(f"{titulo} parte {n}", texto[i : i + 3900])


anotar_em_partes(f"resultado {os.environ['ALVO']} {'FALHOU' if falhou else 'PASSOU'}", relatorio, 3)
if imagem:
    from PIL import Image

    (saida / "imagem.png").write_bytes(base64.b64decode(imagem))
    quadro = Image.open(io.BytesIO(base64.b64decode(imagem))).convert("RGB")
    quadro.thumbnail((320, 320))
    memoria = io.BytesIO()
    quadro.save(memoria, "JPEG", quality=60)
    anotar_em_partes(f"imagem {os.environ['ALVO']}", base64.b64encode(memoria.getvalue()).decode(), 6)
sys.exit(1 if falhou else 0)
