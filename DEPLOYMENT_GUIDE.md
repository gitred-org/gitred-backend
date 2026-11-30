# Documentação Técnica - ForgeJo Compose File

Este documento descreve a configuração técnica do `forgejo-compose-example.yaml`, que define os serviços necessários para rodar o **Forgejo** (self-hosted GitLab alternative) em ambiente Docker.

## Índice

1. [Visão Geral](#visão-geral)
2. [Serviços](#serviços)
   - [MySQL Database](#mysql-database)
   - [ForgeJo API](#forgejo-api)
3. [Configurações Importantes](#configurações-importantes)
   - [FORGEJO_SECURITY_INSTALL_LOCK](#forgejo_security_install_lock)
   - [Não há Build do Front-end](#não-há-build-do-front-end)
4. [Arquitetura e Dependências](#arquitetura-e-dependências)

---

## Visão Geral

O compose file define **dois serviços**:

1. **MySQL** (porta 3306): Banco de dados relacional que armazena todas as informações do Forgejo
2. **ForgeJo API** (porta 3000): Serviço web que atua como substituto para GitLab

---

## Serviços

### MySQL Database

```yaml
mysql:
  image: mysql:8.4
  container_name: forgejo-mysql
  restart: unless-stopped
  environment:
    MYSQL_ROOT_PASSWORD: root_password
    MYSQL_DATABASE: forgejo
    MYSQL_USER: forgejo
    MYSQL_PASSWORD: forgejo_password
  volumes:
    - mysql_data:/var/lib/mysql
  healthcheck:
    test: ["CMD", "mysqladmin", "ping", "-h", "localhost", "-uroot", "-proot_password"]
    interval: 5s
    timeout: 5s
    retries: 20
```

**Descrição:**
- **Imagem**: MySQL Community Server versão 8.4 (mais seguro que o MariaDB recomendado oficialmente)
- **Container name**: `forgejo-mysql` - referência única para acessar o banco
- **Volumes persistentes**: `/var/lib/mysql` é mapeado em `mysql_data` para guardar dados permanentemente
- **Healthcheck**: Verifica se MySQL está respondendo a ping do root
- **Dependência**: O serviço forgejo depende do MySQL estiver saudável antes de iniciar

**Configurações:**
- `MYSQL_ROOT_PASSWORD`: Senha administrativa do MySQL (root)
- `MYSQL_DATABASE`: Nome do banco de dados onde Forgejo será instalado automaticamente
- `MYSQL_USER` e `MYSQL_PASSWORD`: Credenciais para um usuário dedicado ao Forgejo

### ForgeJo API

```yaml
forgejo:
  image: forgejo:leonardo
  container_name: forgejo-api
  restart: unless-stopped
  depends_on:
    mysql:
      condition: service_healthy
  environment:
    USER_UID: 1000
    USER_GID: 1000
    FORGEJO__database__DB_TYPE: mysql
    FORGEJO__database__HOST: mysql:3306
    FORGEJO__database__NAME: forgejo
    FORGEJO__database__USER: forgejo
    FORGEJO__database__PASSWD: forgejo_password
    FORGEJO__server__HTTP_PORT: 3000
    FORGEJO__server__DOMAIN: localhost
    FORGEJO__server__ROOT_URL: http://localhost:3000/
    FORGEJO__security__INSTALL_LOCK: "true"
  volumes:
    - forgejo_data:/data
  ports:
    - "3000:3000"
```

**Descrição:**
- **Imagem**: `forgejo:leonardo` (build customizado)
- **Container name**: `forgejo-api`
- **Requisito de Dependência**: Aguarda o MySQL estar saudável antes de iniciar
- **Ports expostas**: Porta 3000 do container para a porta 3000 na máquina

**Configurações Importantes:**

| Variável | Valor | Descrição |
|----------|-------|-----------|
| `USER_UID` | 1000 | UID do usuário rodando Forgejo no container |
| `USER_GID` | 1000 | GID do usuário rodando Forgejo no container |
| `FORGEJO__database__DB_TYPE` | mysql | Tipo de banco de dados |
| `FORGEJO__database__HOST` | mysql:3306 | Endereço do MySQL (resolvido internamente) |
| `FORGEJO__database__NAME` | forgejo | Nome do banco |
| `FORGEJO__database__USER` | forgejo | Usuário do banco |
| `FORGEJO__database__PASSWD` | forgejo_password | Senha do usuário do banco |
| `FORGEJO__server__HTTP_PORT` | 3000 | Porta HTTP padrão do Forgejo |
| `FORGEJO__server__DOMAIN` | localhost | Domínio para autenticar usuários externos |
| `FORGEJO__server__ROOT_URL` | http://localhost:3000/ | URL raiz da aplicação |
| `FORGEJO__security__INSTALL_LOCK` | true | Bloqueia instalação de novos projetos (ver seção abaixo) |
| `volumes.forgejo_data` | forgejo_data:/data | Dados persistidos no container |

---

## Configurações Importantes

### FORGEJO_SECURITY_INSTALL_LOCK

```yaml
FORGEJO__security__INSTALL_LOCK: "true"
```

**Por que é necessário?**

O `INSTALL_LOCK` é um recurso de segurança do Forgejo que impede a instalação de novos projetos/organizacoes no servidor. Ele foi ativado pelos seguintes motivos:

#### 1. **Proteção contra Automação não Autorizada**
- Impede scripts externos de instalar projetos sem consentimento manual
- Evita instalações acidentais ou mal-intencionadas via API
- Garante que cada nova instalação seja aprovada pelo administrador manualmente

#### 2. **Segurança em Ambiente Controlado**
- Em containers Docker, a possibilidade de execução arbitrária é uma preocupação de segurança
- Impede que processos maliciosos instalem projetos sensíveis
- Limita a superfície de ataque para o serviço web

#### 3. **Controle Administrativo Centralizado**
- Todos os projetos devem ser implantados via CLI do Forgejo ou admin interface
- Evita duplicação de dados em múltiplos servidores com configurações diferentes
- Facilita gerenciar políticas de projeto em nível global

**Como desbloquear:**
Se você precisar instalar um projeto, primeiro desbloqueie:

```yaml
# Em forgejo-compose-example.yaml
FORGEJO__security__INSTALL_LOCK: "false"
```

Depois reinicie o container e instale o projeto via:
```bash
curl http://localhost:3000/install-cli -X POST --data-binary '@cli.json'
```

---

### Não há Build do Front-end

**Importante:** A imagem `forgejo:leonardo` **NÃO executa a build do front-end**.

#### Por que isso ocorre?

1. **Imagens Docker Minimizadas**: As imagens do Forgejo são projetadas para serem leves e focadas no backend (API)
2. **Front-end Separate**: O front-end é renderizado via SPA (Single Page Application) no navegador ou pode ser hospedado externamente
3. **Build Server Externo**: Para builds completos, use um serviço como Nginx ou Apache para hospedar o static content

#### Implicações:

- ✅ **Banco de dados funciona**: O API serve toda a lógica backend corretamente
- ⚠️ **Front-end pode não carregar**: Algumas páginas podem exibir erros do navegador se dependem de assets JavaScript/CSS
- 🔧 **Solução comum**: Hospedar o front-end em um container separado (ex: nginx)

#### Opções de Deploy:

**Opção A: Front-end via Browser** (recomendado para containers leves)
```bash
# O front-end será renderizado e executado diretamente no navegador
# Isso funciona bem para pequenas aplicações ou testes locais
```

**Opção B: Hospedar Front-end em Container Nginx** (para produção)
1. Construa o front-end localmente: `docker build -t forgejo-front .`
2. Hospede em um container nginx com o built static content
3. Configure o frontend a apontar para o API endpoint

**Opção C: Build Server Externo** (produtos grandes)
- Use GitLab CI/CD ou similar para gerar assets
- Hospede os arquivos estáticos em um servidor web separado

---

## Arquitetura e Dependências

### Diagrama de Serviços

```mermaid
graph LR
    A[Navegador do Usuário] -->|HTTP/HTTPS 3000| B[ForgeJo API Container]
    B -->|MySQL Protocol 3306| C[MySQL Database Container]
    C -.->|Health Check| D[Health Monitor]
    
    style A fill:#e1f5ff
    style B fill:#ffe1e1
    style C fill:#e1ffe1
```

### Fluxo de Dados

1. **Usuário faz requisição** → Navegador envia HTTP/HTTPS para port 3000 do container `forgejo-api`
2. **ForgeJo API processa** → Receba a solicitação, execute lógica backend e consulte o MySQL
3. **Dados são retornados** → Respostas JSON ou HTML (dependendo da página solicitada)

### Persistência de Dados

| Container | Volume Docker | Mapeamento Interno | Dados Armazenados |
|-----------|---------------|-------------------|-------------------|
| forgejo-mysql | mysql_data | /var/lib/mysql | Tabelas do MySQL, backups, logs |
| forgejo-api | forgejo_data | /data | Configurações locais, arquivos de projeto, assets específicos |

### Escalabilidade (Atenção!)

⚠️ **Este compose é para DESENVOLVIMENTO e TESTES**

Em produção:
- A instância do MySQL deve ser escalada horizontalmente ou replicada
- Use balanceadores de carga para o API se necessário
- Configure persistent volumes externos (Docker Swarm, Kubernetes) para dados
- Adicione Redis ou Memcached para cache se a aplicação crescer

---

## Comandos Úteis

### Iniciar os Serviços

```bash
# Levantar todos os containers
docker compose -f forgejo-compose-example.yaml up -d

# Verificar o status dos containers
docker compose -f forgejo-compose-example.yaml ps

# Inspecionar logs
docker compose -f forgejo-compose-example.yaml logs -f
```

### Acessar Containers

**Entrar no MySQL container:**
```bash
docker exec -it forgejo-mysql /bin/bash
mysql -uroot -proot_password
```

**Acessar o ForgeJo API container (não recomendado para uso geral):**
```bash
docker exec -it forgejo-api /bin/bash
```

### Entrar no Backend do Docker

```bash
# Executar containers interativamente como se fosse um usuário shell
docker compose -f forgejo-compose-example.yaml up
```

**Observação:** Após iniciar o container, você precisa digitar `CTRL + D` para sair (não use `exit`, pois não funciona nesse modo).

### Instalar Projeto e Configuração Inicial

```bash
# 1. Obter o CLI do ForgeJo
wget https://forgejo.io/shell-install.sh
chmod +x shell-install.sh
./shell-install.sh --cli-json=cli.json

# 2. Executar a instalação no container (desbloqueio necessário)
curl http://localhost:3000/install-cli -X POST --data-binary '@cli.json'

# 3. Acessar o Forgejo via navegador
open http://localhost:3000
```

### Backup de Dados

**Backup do MySQL:**
```bash
docker exec forgejo-mysql mysqldump --all-databases > backup_all_databases.sql
```

**Backup da configuração local:**
```bash
docker cp forgejo-api:/data/ /mnt/backup/forgejo-data-backup/
```

### Limpar e Re-iniciar

```bash
# Remover todos os containers e volumes (CUIDADO!)
docker compose -f forgejo-compose-example.yaml down -v

# Re-iniciar do zero
docker compose -f forgejo-compose-example.yaml up -d
```

---

## Erros Comuns e Soluções

### 1. `500 Internal Server Error`
- **Causa**: Configuração incorreta de banco de dados ou usuário não encontrado
- **Solução**: Verificar logs do container MySQL e API
- **Debug:**
```bash
docker logs forgejo-mysql
docker logs forgejo-api
```

### 2. Erro ao fazer login (500, etc.)
- **Causa**: `INSTALL_LOCK` bloqueia a instalação inicial
- **Solução**: Desbloquear como mostrado na seção anterior

### 3. Front-end não carrega corretamente
- **Causa**: Imagem de container não include frontend, renderização no navegador pode falhar
- **Solução**: Hospedar frontend em servidor web separado ou atualizar o browser para a versão mais recente do Firefox/Chrome para melhorar o suporte à SPA

### 4. Erro de conexão ao banco de dados
- **Causa**: Servidor MySQL não está saudável ou configuração incorreta
- **Solução:**
```bash
docker compose -f forgejo-compose-example.yaml logs mysql
```

---

## Referências e Recursos

- [ForgeJo Site Oficial](https://forgejo.io/)
- [ForgeJo GitHub (Projetos Oficiais)](https://github.com/forgejo)
- [Docker Images do ForgeJo](https://www.docker.com/container-examples/forgejo)
- [Documentação de Segurança para Containers Docker](https://docs.docker.com/compose/compose-file/)

---

## Licenciamento e Autoria

Este compose file é uma adaptação da configuração oficial do ForgeJo. Para uso, modificações ou redistribuição, consulte os termos de licença apropriados conforme indicado na documentação oficial do projeto.
