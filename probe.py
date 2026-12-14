#!/usr/bin/env python3
import argparse
import csv
import getpass
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
import paramiko

TIMEOUT = 5
MAX_WORKERS = 20
LIMITE_LENTO = 2.0
SAIDA_DIR = Path('out')


def ler_hosts(caminho):
    return list(dict.fromkeys(l.strip().lower() for l in
        Path(caminho).read_text(encoding='utf-8-sig').splitlines()
        if l.strip() and not l.lstrip().startswith('#')))


def ler_blacklist(caminho):
    if not caminho or not Path(caminho).exists():
        return {}
    linhas = Path(caminho).read_text(encoding='utf-8-sig').splitlines()
    registros = {}
    for linha in csv.reader(linhas, delimiter=';'):
        if not linha or not linha[0].strip() or linha[0].lstrip().startswith('#'):
            continue
        host = linha[0].strip().lower()
        if host == 'hostname':
            continue
        registros[host] = linha[1].strip() if len(linha) > 1 else 'Exclusão manual'
    return registros


def salvar_blacklist(caminho, registros):
    with open(caminho, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(['hostname', 'motivo'])
        w.writerows(sorted(registros.items()))


def mostrar(registros):
    for i, (host, motivo) in enumerate(sorted(registros.items()), 1):
        print(f'{i:4}  {host:40} {motivo}')


def administrar(args, registros):
    if args.add is not None or args.add_file or args.select:
        hosts = args.add or []
        if args.add_file:
            hosts += ler_hosts(args.add_file)
        if args.select:
            candidatos = ler_hosts(args.select)
            for i, host in enumerate(candidatos, 1):
                print(f'{i:4}  {host}')
            numeros = input('Números ou intervalos (ex.: 1,3-5): ')
            for parte in numeros.split(','):
                limites = parte.strip().split('-')
                a, b = int(limites[0]), int(limites[-1])
                if not 1 <= a <= b <= len(candidatos):
                    raise SystemExit('Seleção fora da lista.')
                hosts += candidatos[a-1:b]
        motivo = args.reason or input('Motivo: ')
        for host in hosts:
            registros[host.strip().lower()] = motivo
        salvar_blacklist(args.blacklist, registros)
        mostrar(registros)
        return
    while True:
        mostrar(registros)
        acao = input('[A] Adicionar [E] Editar [R] Remover [L] Listar [S] Sair: ').lower()
        if acao == 's':
            return
        if acao in ('a', 'e', 'r'):
            host = input('Hostname: ').strip().lower()
            if acao == 'r':
                registros.pop(host, None)
            elif host:
                registros[host] = input('Motivo: ')
            salvar_blacklist(args.blacklist, registros)


def rede(host):
    try:
        socket.getaddrinfo(host, 22, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return 'Nome não encontrado no DNS'
    p = subprocess.run(['ping', '-c', '1', '-W', str(TIMEOUT), host],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if p.returncode:
        return 'Não responde ao ping'
    try:
        with socket.create_connection((host, 22), timeout=TIMEOUT):
            pass
    except OSError:
        return 'Porta SSH 22 inacessível'
    return ''


def conectar(host, usuario, senha):
    cliente = paramiko.SSHClient()
    cliente.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        cliente.connect(host, username=usuario, password=senha,
                        timeout=TIMEOUT, banner_timeout=TIMEOUT,
                        auth_timeout=TIMEOUT, look_for_keys=False, allow_agent=False)
        return cliente
    except Exception:
        cliente.close()
        raise


def validar(candidatos, usuario):
    senha = getpass.getpass(f'Senha para {usuario}: ')
    rejeicoes = 0
    for host in candidatos:
        while True:
            try:
                cliente = conectar(host, usuario, senha)
                cliente.close()
                print(f'Senha validada em {host}.')
                return senha
            except paramiko.AuthenticationException:
                rejeicoes += 1
                if rejeicoes == 2:
                    raise SystemExit('Duas autenticações rejeitadas. Sondagem encerrada.')
                senha = getpass.getpass('Autenticação rejeitada. Digite a senha novamente: ')
            except (OSError, paramiko.SSHException) as e:
                print(f'{host}: não foi possível validar a senha ({e}).')
                break
    raise SystemExit('Nenhum servidor permitiu validar a senha.')


def sondar(host, usuario, senha):
    inicio = time.monotonic()
    cliente = None
    try:
        cliente = conectar(host, usuario, senha)
        _, stdout, _ = cliente.exec_command('uname -s', timeout=TIMEOUT)
        sistema = stdout.read().decode(errors='replace').strip()
        if sistema != 'Linux':
            return ('Excluído', sistema or 'Sistema não identificado',
                    'Não confirmou Linux', '')
        _, stdout, _ = cliente.exec_command('cat /etc/os-release', timeout=TIMEOUT)
        dados = stdout.read().decode(errors='replace')
        nome = next((l.split('=', 1)[1].strip('"') for l in dados.splitlines()
                     if l.startswith('PRETTY_NAME=')), '')
        if not nome:
            return ('Pendente', 'Linux', 'Distribuição não identificada', '')
        ms = round((time.monotonic() - inicio) * 1000)
        return ('Linux', nome, 'Acesso lento' if ms > LIMITE_LENTO * 1000 else 'Acesso confirmado', ms)
    except paramiko.AuthenticationException:
        return ('Pendente', 'Não identificado', 'Autenticação rejeitada', '')
    except (OSError, paramiko.SSHException) as e:
        return ('Pendente', 'Não identificado', 'Falha na sessão ou execução SSH', '')
    finally:
        if cliente:
            cliente.close()


def relatorio(resultados):
    SAIDA_DIR.mkdir(exist_ok=True)
    pasta = SAIDA_DIR / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    pasta.mkdir()
    with (pasta / 'relatorio.csv').open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f, delimiter=';')
        w.writerow(['Servidor', 'Situação', 'Sistema', 'Motivo', 'Tempo SSH (ms)'])
        for host, dados in sorted(resultados.items()):
            w.writerow([host, *dados])
    linux = [h for h, d in sorted(resultados.items()) if d[0] == 'Linux']
    (pasta / 'linux.txt').write_text(''.join(h + '\n' for h in linux), encoding='utf-8')
    salvar_blacklist(pasta / 'exclusoes.csv', {h: d[2] if d[1] == 'Não identificado' else f'{d[1]}: {d[2]}'
        for h, d in resultados.items() if d[0] != 'Linux'})
    print(f'\nLinux confirmados: {len(linux)} de {len(resultados)}. Arquivos: {pasta}')


def interativo(args):
    hosts = ler_hosts(args.arquivo)
    registros = ler_blacklist(args.blacklist)
    caminho = Path(args.linux_file)
    linux = set(ler_hosts(caminho)) if caminho.exists() else set()
    resultados = {}
    senha = None
    motivos = ['Windows', 'Appliance de rede', 'Equipamento de telefonia',
               'Equipamento de armazenamento', 'Servidor desativado',
               'Fora do escopo de administração']
    try:
        for i, host in enumerate(hosts, 1):
            if host in registros or host in linux:
                continue
            dados = ('Pendente', 'Não identificado', 'Não sondado', '')
            while True:
                print(f'\n[{i}/{len(hosts)}] {host}')
                acao = input('[B] Blacklist [S] Sondar [L] Linux [P] Pular [Q] Sair: ').strip().lower()
                if acao == 'q':
                    return
                if acao == 's':
                    motivo = rede(host)
                    if motivo:
                        dados = ('Pendente', 'Não identificado', motivo, '')
                    else:
                        if senha is None:
                            senha = validar([args.auth_host or host], args.usuario)
                        dados = sondar(host, args.usuario, senha)
                    print(' | '.join(map(str, dados)))
                    resultados[host] = dados
                    continue
                if acao == 'b':
                    for n, motivo in enumerate(motivos, 1):
                        print(f'{n}. {motivo}')
                    print('7. Outro motivo')
                    escolha = input('Motivo: ').strip()
                    if escolha in ('1', '2', '3', '4', '5', '6'):
                        motivo = motivos[int(escolha)-1]
                    elif escolha == '7':
                        motivo = input('Descrição: ').strip()
                        if not motivo:
                            continue
                    else:
                        continue
                    registros[host] = motivo
                    salvar_blacklist(args.blacklist, registros)
                    resultados[host] = ('Excluído', dados[1], motivo, dados[3])
                    break
                if acao == 'l':
                    linux.add(host)
                    caminho.write_text(''.join(h + '\n' for h in sorted(linux)), encoding='utf-8')
                    resultados[host] = dados if dados[0] == 'Linux' else (
                        'Linux', 'Linux', 'Classificação manual', '')
                    break
                if acao == 'p':
                    resultados[host] = ('Pendente', dados[1], dados[2], dados[3])
                    break
    except (KeyboardInterrupt, EOFError):
        print('\nSessão interrompida.')
    finally:
        if resultados:
            relatorio(resultados)
        print(f'Lista Linux: {caminho} | Blacklist: {args.blacklist}')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('arquivo', nargs='?')
    p.add_argument('usuario', nargs='?')
    p.add_argument('--blacklist')
    p.add_argument('--add', nargs='+')
    p.add_argument('--add-file')
    p.add_argument('--select')
    p.add_argument('--reason')
    p.add_argument('--auth-host', help='Servidor Linux conhecido para validar a senha')
    p.add_argument('--interactive', action='store_true')
    p.add_argument('--linux-file', default='linux.txt')
    args = p.parse_args()
    if args.interactive:
        if not (args.arquivo and args.usuario and args.blacklist):
            p.error('--interactive exige arquivo, usuario e --blacklist.')
        if args.add or args.add_file or args.select or args.reason:
            p.error('Não combine edição em lote com --interactive.')
        caminhos = [Path(x).resolve() for x in (args.arquivo, args.blacklist, args.linux_file)]
        if len(set(caminhos)) != 3:
            p.error('Use arquivos distintos para entrada, blacklist e lista Linux.')
        interativo(args)
        return
    if not args.arquivo:
        if not args.blacklist:
            p.error('Informe uma lista de hosts ou --blacklist.')
        administrar(args, ler_blacklist(args.blacklist))
        return
    if not args.usuario:
        p.error('Informe o usuário SSH.')
    if args.add or args.add_file or args.select or args.reason:
        p.error('Use os argumentos de edição sem uma lista posicional.')
    caminho = args.blacklist
    registros = ler_blacklist(caminho)
    resultados, candidatos = {}, []
    for host in ler_hosts(args.arquivo):
        if host in registros:
            resultados[host] = ('Ignorado', 'Não identificado', registros[host], '')
            continue
        motivo = rede(host)
        if motivo:
            resultados[host] = ('Excluído', 'Não identificado', motivo, '')
            registros[host] = motivo
        else:
            candidatos.append(host)
    # Persiste exclusões de rede mesmo se a validação de senha falhar.
    if caminho:
        salvar_blacklist(caminho, registros)
    if candidatos:
        referencias = [args.auth_host] if args.auth_host else candidatos
        senha = validar(referencias, args.usuario)
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futuros = {pool.submit(sondar, h, args.usuario, senha): h for h in candidatos}
            for futuro in as_completed(futuros):
                host = futuros[futuro]
                dados = futuro.result()
                resultados[host] = dados
                if dados[0] == 'Excluído':
                    registros[host] = f'{dados[1]}: {dados[2]}'
                print(f'{host:40} {dados[0]:10} {dados[1]} — {dados[2]}')
    if caminho:
        salvar_blacklist(caminho, registros)
    relatorio(resultados)


if __name__ == '__main__':
    main()