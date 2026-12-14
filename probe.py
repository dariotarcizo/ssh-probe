#!/usr/bin/env python3
"""Etapa 1 - verifica acesso SSH em uma lista de hosts.

Uso:
    python3 probe.py hosts.txt usuario
"""

import csv
import getpass
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import paramiko

# ---------------------------------------------------------------
# parametros de ajuste
# ---------------------------------------------------------------
TIMEOUT = 5              # segundos, por fase da conexao
LIMITE_LENTO = 2.0       # acima disso o host e classificado como LENTO
MAX_WORKERS = 20         # conexoes simultaneas
SAIDA_DIR = Path("out")


def classificar(hostname, usuario, senha, porta=22):
    """Sonda um host e devolve um dicionario com o resultado."""
    inicio = time.monotonic()
    r = {
        "hostname": hostname,
        "status": None,
        "latencia_ms": None,
        "detalhe": "",
        "sondado_em": datetime.now().isoformat(timespec="seconds"),
    }

    # 1. TCP primeiro: separa "nao existe rede" de "SSH recusou"
    try:
        with socket.create_connection((hostname, porta), timeout=TIMEOUT):
            pass
    except socket.gaierror:
        r["status"], r["detalhe"] = "INACESSIVEL", "hostname nao resolve"
        return r
    except socket.timeout:
        r["status"], r["detalhe"] = "INACESSIVEL", "timeout TCP"
        return r
    except ConnectionRefusedError:
        r["status"], r["detalhe"] = "INACESSIVEL", "porta recusada"
        return r
    except OSError as e:
        r["status"], r["detalhe"] = "INACESSIVEL", f"erro de rede: {e}"
        return r

    # 2. handshake SSH com autenticacao por senha
    cliente = paramiko.SSHClient()
    cliente.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        cliente.connect(
            hostname=hostname,
            port=porta,
            username=usuario,
            password=senha,
            timeout=TIMEOUT,
            banner_timeout=TIMEOUT,
            auth_timeout=TIMEOUT,
            look_for_keys=False,   # nao tenta chave
            allow_agent=False,     # nao consulta o agente
        )
    except paramiko.AuthenticationException:
        r["status"], r["detalhe"] = "AUTH_FALHOU", "senha rejeitada"
        return r
    except paramiko.SSHException as e:
        r["status"], r["detalhe"] = "INACESSIVEL", f"falha SSH: {e}"
        return r
    except socket.timeout:
        r["status"], r["detalhe"] = "INACESSIVEL", "timeout no banner"
        return r

    # 3. comando de prova: conectar nao e o mesmo que executar
    try:
        _, stdout, _ = cliente.exec_command("echo ok", timeout=TIMEOUT)
        saida = stdout.read().decode(errors="replace").strip()
        if saida != "ok":
            r["status"], r["detalhe"] = "DEGRADADO", f"comando retornou {saida!r}"
            return r
    except Exception as e:
        r["status"], r["detalhe"] = "DEGRADADO", f"exec falhou: {e}"
        return r
    finally:
        cliente.close()

    latencia = (time.monotonic() - inicio) * 1000
    r["latencia_ms"] = round(latencia)
    r["status"] = "LENTO" if latencia / 1000 > LIMITE_LENTO else "OK"
    return r


def ler_hosts(caminho):
    """Le um hostname por linha, ignorando vazias e comentarios."""
    nomes = []
    for linha in Path(caminho).read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if linha and not linha.startswith("#"):
            nomes.append(linha)
    return nomes


def main():
    if len(sys.argv) < 3:
        sys.exit("uso: python3 probe.py  ")

    arquivo, usuario = sys.argv[1], sys.argv[2]
    if not Path(arquivo).exists():
        sys.exit(f"arquivo nao encontrado: {arquivo}")

    hosts = ler_hosts(arquivo)
    if not hosts:
        sys.exit("nenhum host na lista")

    # senha digitada uma unica vez, sem eco na tela e sem gravar em disco
    senha = getpass.getpass(f"senha para {usuario}: ")

    print(f"\nsondando {len(hosts)} hosts com o usuario '{usuario}'\n")

    resultados = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futuros = {pool.submit(classificar, h, usuario, senha): h for h in hosts}
        for futuro in as_completed(futuros):
            r = futuro.result()
            resultados.append(r)
            print(f"{r['status']:<14} {r['hostname']:<32} {r['detalhe']}")

    # ordena para o relatorio ficar legivel: problemas primeiro
    ordem = {"INACESSIVEL": 0, "AUTH_FALHOU": 1, "DEGRADADO": 2, "LENTO": 3, "OK": 4}
    resultados.sort(key=lambda r: (ordem.get(r["status"], 9), r["hostname"]))

    # resumo por status
    contagem = {}
    for r in resultados:
        contagem[r["status"]] = contagem.get(r["status"], 0) + 1

    print("\n" + "-" * 58)
    for status, qtd in sorted(contagem.items()):
        print(f"{status:<14} {qtd}")
    print("-" * 58)

    # arquivo de saida
    SAIDA_DIR.mkdir(exist_ok=True)
    saida = SAIDA_DIR / f"probe_{datetime.now():%Y%m%d_%H%M%S}.csv"
    with open(saida, "w", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=list(resultados[0].keys()))
        escritor.writeheader()
        escritor.writerows(resultados)

    print(f"\nrelatorio salvo em {saida}")


if __name__ == "__main__":
    main()