# SSH Probe

Ferramenta Python para sondagem SSH e qualificação
de inventário Linux.

## Funcionalidades

- Verificação de conectividade.
- Validação inicial de credenciais.
- Sondagem SSH em paralelo.
- Gerenciamento de blacklist.
- Qualificação interativa do inventário.
- Geração de relatórios.

## Plataforma de execução

Linux.

O código pode ser editado e versionado no Windows,
mas as verificações de conectividade utilizam
comandos específicos do Linux.

## Dependências

- Python 3
- Paramiko
- Comando ping disponível no sistema

## Instalação no Linux

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt

## Ambiente de desenvolvimento no Windows

    py -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt

## Utilização no Linux

    python3 probe.py --help

## Documentação

O desenvolvimento deste projeto é documentado
no blog Sysadmin Urbano.

https://sysadminurbano.blogspot.com/