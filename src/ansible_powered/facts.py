"""Lazy remote fact collection with a short TTL cache."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from .models import CanonicalHost
from .settings import DEFAULT_FACT_COLLECTION_TIMEOUT_SECONDS, DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS


@dataclass(frozen=True, slots=True)
class FactDefinition:
    key: str
    group: str
    command: str
    requires_sudo: bool = False


FACT_DEFINITIONS = (
    FactDefinition("hostname", "base", "hostname 2>/dev/null || true"),
    FactDefinition("kernel", "base", "uname -sr 2>/dev/null || true"),
    FactDefinition("uptime", "base", "uptime -p 2>/dev/null || uptime 2>/dev/null || true"),
    FactDefinition("uptime_since", "base", "uptime -s 2>/dev/null || true"),
    FactDefinition(
        "load",
        "base",
        "awk '{print $1\" \"$2\" \"$3}' /proc/loadavg 2>/dev/null || true",
    ),
    FactDefinition("memory", "base", "free -h 2>/dev/null | awk '/^Mem:/ {print $3\"/\"$2}' || true"),
    FactDefinition("root_fs", "base", "df -h / 2>/dev/null | awk 'NR==2 {print $3\"/\"$2\" (\"$5\")\"}' || true"),
    FactDefinition("reboot_required", "packages", "[ -f /var/run/reboot-required ] && printf yes || printf no"),
    FactDefinition(
        "os_pretty_name",
        "packages",
        "grep -i '^pretty_name=' /etc/os-release 2>/dev/null | cut -d= -f2- | sed 's/\"//g' | sed 's/([^)]*)//' | head -1",
    ),
    FactDefinition("outdated_packages", "packages", "apt list --upgradable 2>/dev/null | grep -c '/' || true"),
    FactDefinition(
        "private_ipv4",
        "network",
        "ip -o -4 addr show 2>/dev/null | awk '$2 !~ /^(lo|docker|br-|veth)/ {print $4}' | sort -V | xargs",
    ),
    FactDefinition(
        "docker_ipv4",
        "network",
        "ip -o -4 addr show 2>/dev/null | awk '$2 ~ /^(docker|br-|veth)/ {print $4}' | sort -V | xargs",
    ),
    FactDefinition(
        "external_ipv4",
        "network",
        "curl -fsS --max-time 2 ifconfig.me 2>/dev/null || printf n/a",
    ),
    FactDefinition("passwordless_sudo", "security", "sudo -n true >/dev/null 2>&1 && printf yes || printf no", True),
    FactDefinition(
        "ssh_password_authentication",
        "security",
        "sudo -n sshd -T 2>/dev/null | awk 'tolower($1)==\"passwordauthentication\" {print $2; exit}'",
        True,
    ),
    FactDefinition(
        "ssh_permit_root_login",
        "security",
        "sudo -n sshd -T 2>/dev/null | awk 'tolower($1)==\"permitrootlogin\" {print $2; exit}'",
        True,
    ),
    FactDefinition(
        "ssh_permit_empty_passwords",
        "security",
        "sudo -n sshd -T 2>/dev/null | awk 'tolower($1)==\"permitemptypasswords\" {print $2; exit}'",
        True,
    ),
    FactDefinition("ufw_status", "security", "sudo -n ufw status 2>/dev/null | head -1", True),
    FactDefinition("nginx_server_tokens", "security", "grep -i server_tokens /etc/nginx/nginx.conf 2>/dev/null | grep -v '^#' | head -1 || true"),
    FactDefinition("docker_version", "stack", "command -v docker >/dev/null && docker --version | awk '{print $3}' | sed 's/,$//' || true"),
    FactDefinition("podman_version", "stack", "command -v podman >/dev/null && podman --version | awk '{print $3}' || true"),
    FactDefinition(
        "nginx_present",
        "stack",
        "if command -v nginx >/dev/null 2>&1; then printf yes; "
        "elif command -v dpkg-query >/dev/null 2>&1 && dpkg-query -W nginx nginx-core nginx-extras nginx-full 2>/dev/null | grep -q .; then printf yes; "
        "elif command -v rpm >/dev/null 2>&1 && rpm -q nginx >/dev/null 2>&1; then printf yes; "
        "else printf no; fi",
    ),
    FactDefinition(
        "nginx_enabled",
        "stack",
        "if command -v systemctl >/dev/null 2>&1; then systemctl is-enabled nginx.service 2>/dev/null || printf disabled; "
        "else printf n/a; fi",
    ),
    FactDefinition("nginx_version", "stack", "command -v nginx >/dev/null && nginx -v 2>&1 | cut -d/ -f2 || true"),
    FactDefinition("apache_version", "stack", "command -v apache2 >/dev/null && apache2 -v | head -n1 | awk '{print $3}' | cut -d/ -f2 || true"),
    FactDefinition("httpd_version", "stack", "command -v httpd >/dev/null && httpd -v | head -n1 | awk '{print $3}' | cut -d/ -f2 || true"),
    FactDefinition("python_version", "stack", "command -v python3 >/dev/null && python3 --version | awk '{print $2}' || true"),
    FactDefinition("node_version", "stack", "command -v node >/dev/null && node -v | tr -d v || true"),
    FactDefinition("pm2_version", "stack", "command -v pm2 >/dev/null && (pm2 -v 2>/dev/null || sudo -n bash -i -c 'pm2 -v' 2>/dev/null) || true"),
    FactDefinition("php_version", "stack", "command -v php >/dev/null && php -v | head -n1 | awk '{print $2}' || true"),
    FactDefinition("java_version", "stack", "command -v java >/dev/null && java -version 2>&1 | head -n1 | awk -F '\"' '{print $2}' || true"),
    FactDefinition("go_version", "stack", "command -v go >/dev/null && go version | awk '{print $3}' | sed 's/^go//' || true"),
    FactDefinition("postgres_version", "stack", "command -v psql >/dev/null && psql --version | awk '{print $3}' || true"),
    FactDefinition("mysql_version", "stack", "command -v mysql >/dev/null && mysql --version | awk '{print $3}' || true"),
    FactDefinition("redis_version", "stack", "command -v redis-server >/dev/null && redis-server --version | awk '{print $4}' | cut -d= -f2 || true"),
    FactDefinition("mongodb_version", "stack", "command -v mongod >/dev/null && mongod --version | head -1 | grep -o '[0-9.]*' | head -1 || true"),
    FactDefinition("openvpn_version", "stack", "command -v openvpn >/dev/null && openvpn --version | head -n1 | awk '{print $2}' || true"),
    FactDefinition("wireguard_version", "stack", "command -v wg >/dev/null && wg --version | awk '{print $2}' | tr -d v || true"),
    FactDefinition("pritunl_version", "stack", "command -v pritunl >/dev/null && pritunl version | head -1 | awk '{print $2}' || true"),
    FactDefinition("tailscale_version", "stack", "command -v tailscale >/dev/null && tailscale version | head -n1 || true"),
    FactDefinition("jumpserver_version", "stack", "command -v jumpserver >/dev/null && docker ps -f 'name=jms_core' 2>/dev/null | tail -1 | awk '{print $2}' | awk -F: '{print $2}' || true"),
    FactDefinition("largest_dir", "storage", "find / -mindepth 3 -maxdepth 3 -xdev -type d -exec du -shx {} + 2>/dev/null | sort -rh | head -n 1", True),
    FactDefinition(
        "stack_summary",
        "stack",
        "apps=(); "
        "[ -f /etc/os-release ] && . /etc/os-release && apps+=(\"$ID-$(printf %s \"$VERSION_ID\" | cut -d. -f1,2)\"); "
        "command -v nginx >/dev/null && apps+=(\"nginx-$(nginx -v 2>&1 | cut -d/ -f2 | cut -d. -f1,2)\"); "
        "command -v docker >/dev/null && apps+=(\"docker-$(docker --version | awk '{print $3}' | cut -d. -f1,2)\"); "
        "command -v podman >/dev/null && apps+=(\"podman-$(podman --version | awk '{print $3}' | cut -d. -f1,2)\"); "
        "command -v apache2 >/dev/null && apps+=(\"apache-$(apache2 -v | head -n1 | awk '{print $3}' | cut -d/ -f2 | cut -d. -f1,2)\"); "
        "command -v httpd >/dev/null && apps+=(\"httpd-$(httpd -v | head -n1 | awk '{print $3}' | cut -d/ -f2 | cut -d. -f1,2)\"); "
        "command -v node >/dev/null && apps+=(\"node-$(node -v | tr -d v | cut -d. -f1,2)\"); "
        "command -v python3 >/dev/null && apps+=(\"python-$(python3 --version | awk '{print $2}' | cut -d. -f1,2)\"); "
        "command -v php >/dev/null && apps+=(\"php-$(php -v | head -n1 | awk '{print $2}' | cut -d. -f1,2)\"); "
        "command -v java >/dev/null && apps+=(\"java-$(java -version 2>&1 | head -n1 | awk -F '\\\"' '{print $2}' | cut -d. -f1,2)\"); "
        "command -v go >/dev/null && apps+=(\"go-$(go version | awk '{print $3}' | sed 's/^go//' | cut -d. -f1,2)\"); "
        "command -v psql >/dev/null && apps+=(\"postgres-$(psql --version | awk '{print $3}' | cut -d. -f1,2)\"); "
        "command -v mysql >/dev/null && apps+=(\"mysql-$(mysql --version | awk '{print $3}' | cut -d. -f1-3)\"); "
        "command -v redis-server >/dev/null && apps+=(\"redis-$(redis-server --version | awk '{print $4}' | cut -d= -f2 | cut -d. -f1,2)\"); "
        "command -v openvpn >/dev/null && apps+=(\"openvpn-$(openvpn --version | head -n1 | awk '{print $2}' | cut -d. -f1,2)\"); "
        "command -v wg >/dev/null && apps+=(\"wg-$(wg --version | awk '{print $2}' | tr -d v | cut -d. -f1,2)\"); "
        "command -v tailscale >/dev/null && apps+=(\"tailscale-$(tailscale version | head -n1)\"); "
        "printf '%s' \"$(printf '%s, ' \"${apps[@]}\" | sed 's/, $//')\"",
    ),
)


@dataclass(slots=True)
class HostFacts:
    values: dict[str, str]
    fetched_at: float
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


class FactCache:
    def __init__(self, ttl_seconds: float) -> None:
        self.ttl_seconds = ttl_seconds
        self._facts: dict[str, HostFacts] = {}
        self._inflight: dict[str, asyncio.Task[HostFacts]] = {}

    def get_cached(self, host: CanonicalHost, now: float | None = None) -> HostFacts | None:
        current_time = time.monotonic() if now is None else now
        facts = self._facts.get(host.name)
        if facts is None:
            return None
        if current_time - facts.fetched_at > self.ttl_seconds:
            return None
        return facts

    def get_stored(self, host: CanonicalHost) -> HostFacts | None:
        return self._facts.get(host.name)

    def cached_by_host(self) -> dict[str, HostFacts]:
        return dict(self._facts)

    def clear(self) -> None:
        self._facts.clear()

    def next_refresh_at(self, host: CanonicalHost) -> float | None:
        facts = self._facts.get(host.name)
        if facts is None:
            return None
        return facts.fetched_at + self.ttl_seconds

    async def get_or_collect(
        self,
        host: CanonicalHost,
        *,
        force: bool = False,
        timeout: float = DEFAULT_FACT_COLLECTION_TIMEOUT_SECONDS,
        connect_timeout: float = DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS,
        fact_groups: list[str] | None = None,
    ) -> HostFacts:
        cached = self.get_cached(host)
        if cached is not None and not force:
            return cached

        task = self._inflight.get(host.name)
        if task is None or force:
            task = asyncio.create_task(
                collect_host_facts(
                    host,
                    timeout=timeout,
                    connect_timeout=connect_timeout,
                    fact_groups=fact_groups,
                )
            )
            self._inflight[host.name] = task

        try:
            facts = await task
        finally:
            self._inflight.pop(host.name, None)

        self._facts[host.name] = facts
        return facts


async def collect_host_facts(
    host: CanonicalHost,
    timeout: float = DEFAULT_FACT_COLLECTION_TIMEOUT_SECONDS,
    connect_timeout: float = DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS,
    fact_groups: list[str] | None = None,
) -> HostFacts:
    command = build_ssh_command(host, connect_timeout=connect_timeout, fact_groups=fact_groups)

    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        if timeout <= 0:
            stdout, stderr = await process.communicate()
        else:
            try:
                stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
            except TimeoutError:
                process.kill()
                await process.communicate()
                return HostFacts(values={}, fetched_at=time.monotonic(), error="fact collection timed out")
    except OSError as exc:
        return HostFacts(values={}, fetched_at=time.monotonic(), error=str(exc))

    if process.returncode != 0:
        message = stderr.decode(errors="replace").strip() or f"ssh exited with {process.returncode}"
        return HostFacts(values={}, fetched_at=time.monotonic(), error=message)

    return HostFacts(
        values=parse_fact_output(stdout.decode(errors="replace")),
        fetched_at=time.monotonic(),
    )


def build_ssh_command(
    host: CanonicalHost,
    connect_timeout: float = DEFAULT_SSH_CONNECT_TIMEOUT_SECONDS,
    fact_groups: list[str] | None = None,
) -> list[str]:
    destination = host.connection.hostname
    if host.connection.user:
        destination = f"{host.connection.user}@{destination}"

    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "NumberOfPasswordPrompts=0",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"ConnectTimeout={connect_timeout:g}",
        "-p",
        str(host.connection.port),
    ]
    if host.connection.private_key_file:
        command.extend(["-i", host.connection.private_key_file])

    command.extend([destination, build_fact_command(fact_groups)])
    return command


def build_fact_command(fact_groups: list[str] | None = None) -> str:
    enabled_groups = {"base"} if fact_groups is None else set(fact_groups)
    commands = []
    for definition in FACT_DEFINITIONS:
        if definition.group not in enabled_groups:
            continue
        commands.append(
            f"printf '{definition.key}='; "
            f"({definition.command}) 2>/dev/null | tr '\\n' ' ' | sed 's/[[:space:]]*$//'; "
            "printf '\\n'"
        )
    return "; ".join(commands)


def parse_fact_output(output: str) -> dict[str, str]:
    facts: dict[str, str] = {}
    for line in output.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        facts[key] = value.strip()
    return facts
