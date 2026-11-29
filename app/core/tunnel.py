"""
Módulo de gestión del túnel de Playit.gg.
Automatiza la descarga del binario de playit, gestiona el proceso en segundo plano,
detecta enlaces de vinculación y resuelve la dirección pública para multijugador.
"""

import asyncio
import os
import platform
import re
from pathlib import Path
from typing import Deque, List, Optional
from collections import deque
import httpx


class PlayitTunnelManager:
    """Administrador del túnel de red Playit.gg."""

    VERSION_PLAYIT = "2.0.2-dual"
    TAG_PLAYIT = "2.0.2"
    URL_RELEASES_PLAYIT = f"https://github.com/playit-cloud/playit-agent/releases/download/v{TAG_PLAYIT}"
    PLAYIT_RELEASES_URL = URL_RELEASES_PLAYIT

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.bin_dir = self.base_dir / "bin"
        self.config_file = self.base_dir / "playit.toml"
        self.socket_file = self.base_dir / "playit.sock"
        self.version_file = self.bin_dir / ".playit_version"
        self.daemon_process: Optional[asyncio.subprocess.Process] = None
        self.process: Optional[asyncio.subprocess.Process] = None
        self.state: str = "STOPPED"
        self.claim_url: Optional[str] = None
        self.public_address: Optional[str] = None
        self.logs: Deque[str] = deque(maxlen=200)
        self._daemon_reader_task: Optional[asyncio.Task] = None
        self._reader_task: Optional[asyncio.Task] = None
        self._refreshing_addr: bool = False
        self._refresh_attempted: bool = False
        self._lock = asyncio.Lock()

    @property
    def ruta_binario(self) -> Path:
        """Ruta al ejecutable CLI local de Playit."""
        return self.bin_dir / "playit"

    @property
    def ruta_daemon(self) -> Path:
        """Ruta al demonio local playitd."""
        return self.bin_dir / "playitd"

    # Alias de compatibilidad
    binary_path = ruta_binario

    async def _descargar_binario(self, cliente: httpx.AsyncClient, recurso: str, destino: Path) -> None:
        """Descarga un binario oficial de Playit y le asigna permisos de ejecución."""
        url_descarga = f"{self.URL_RELEASES_PLAYIT}/{recurso}"
        self.logs.append(f"[PLAYIT] Descargando {recurso} (v{self.TAG_PLAYIT})...")
        async with cliente.stream("GET", url_descarga) as res:
            res.raise_for_status()
            with open(destino, "wb") as f:
                async for bloque in res.aiter_bytes(65536):
                    f.write(bloque)
        os.chmod(str(destino), 0o755)

    async def asegurar_binario_instalado(self) -> Path:
        """Descarga e instala playitd y playit-cli v2.0.2 si no están en la versión requerida."""
        version_actual = ""
        if self.version_file.exists():
            try:
                version_actual = self.version_file.read_text(encoding="utf-8").strip()
            except Exception:
                version_actual = ""

        if (
            self.ruta_binario.exists()
            and self.ruta_daemon.exists()
            and os.access(str(self.ruta_binario), os.X_OK)
            and os.access(str(self.ruta_daemon), os.X_OK)
            and version_actual == self.VERSION_PLAYIT
        ):
            return self.ruta_binario

        self.bin_dir.mkdir(parents=True, exist_ok=True)
        arquitectura = platform.machine().lower()
        sufijo_arch = "linux-aarch64" if "arm" in arquitectura or "aarch64" in arquitectura else "linux-amd64"

        async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as cliente:
            await self._descargar_binario(cliente, f"playit-{sufijo_arch}", self.ruta_daemon)
            await self._descargar_binario(cliente, f"playit-cli-{sufijo_arch}", self.ruta_binario)

        try:
            self.version_file.write_text(self.VERSION_PLAYIT, encoding="utf-8")
        except Exception:
            pass
        self.logs.append(f"[PLAYIT] Agente Playit v{self.TAG_PLAYIT} (playitd + playit-cli) instalado.")
        return self.ruta_binario

    async def _procesar_linea_playit(self, linea_limpia: str) -> None:
        """Analiza una línea de salida de playitd/playit-cli para actualizar estado, claim_url e IP."""
        self.logs.append(linea_limpia)

        match_claim = re.search(r"https://playit\.gg/claim/[a-zA-Z0-9]+", linea_limpia)
        if match_claim:
            self.claim_url = match_claim.group(0)
            self.state = "WAITING_CLAIM"

        match_dir = re.search(r"([a-zA-Z0-9\-\.]+\.(?:ply\.gg|playit\.gg)(?::\d+)?)", linea_limpia)
        if match_dir:
            self.public_address = match_dir.group(1)
            self.state = "RUNNING"
            self.claim_url = None

        minus = linea_limpia.lower()
        if any(tok in minus for tok in ("tunnel running", "connection established", "registered", "control_feed", "playit connected", "tunnels loaded")):
            self.state = "RUNNING"
            self.claim_url = None
            if not self.public_address and not self._refresh_attempted:
                self._refresh_attempted = True
                asyncio.create_task(self._refrescar_direccion_demorado())

    async def _leer_salida_daemon(self) -> None:
        """Lee la salida del demonio playitd y actualiza el estado cuando termina."""
        proc = self.daemon_process
        if not proc or not proc.stdout:
            return
        try:
            while True:
                line_bytes = await proc.stdout.readline()
                if not line_bytes:
                    break
                linea = re.sub(r"\x1b\[[0-9;]*m", "", line_bytes.decode("utf-8", errors="replace").rstrip("\r\n"))
                await self._procesar_linea_playit(linea)
        except (asyncio.CancelledError, RuntimeError):
            pass
        finally:
            try:
                await proc.wait()
            except Exception:
                pass
            if self.daemon_process is proc:
                self.state = "STOPPED"
                self.daemon_process = None
                self.logs.append("[PLAYIT] El proceso playitd se detuvo.")

    async def iniciar(self) -> bool:
        """Inicia playitd y conecta playit-cli (setup si falta playit.toml, attach si ya existe)."""
        async with self._lock:
            if self.state in ("RUNNING", "WAITING_CLAIM", "STARTING") and self.daemon_process and self.daemon_process.returncode is None:
                return True

            for tarea in (self._reader_task, self._daemon_reader_task):
                if tarea and not tarea.done():
                    tarea.cancel()
                    try:
                        await asyncio.wait_for(tarea, timeout=1.0)
                    except Exception:
                        pass
            self._reader_task = None
            self._daemon_reader_task = None

            try:
                ruta_cli = await self.asegurar_binario_instalado()
            except Exception as e:
                self.logs.append(f"[PLAYIT] Error al instalar los binarios: {e}")
                return False

            if self.socket_file.exists():
                try:
                    self.socket_file.unlink()
                except Exception:
                    pass

            self.state = "STARTING"
            self.claim_url = None
            self.public_address = None
            self._refresh_attempted = False
            self.logs.append(f"[PLAYIT] Iniciando playitd con configuración: {self.config_file}")

            cmd_daemon = [
                str(self.ruta_daemon),
                "--secret-path",
                str(self.config_file),
                "--socket-path",
                str(self.socket_file),
            ]
            try:
                self.daemon_process = await asyncio.create_subprocess_exec(
                    *cmd_daemon,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    cwd=str(self.base_dir),
                )
            except Exception as e:
                self.state = "STOPPED"
                self.logs.append(f"[PLAYIT] Error al iniciar playitd: {e}")
                return False

            self._daemon_reader_task = asyncio.create_task(self._leer_salida_daemon())

            # Esperar a que playitd cree el socket IPC (hasta 5s)
            for _ in range(25):
                if self.socket_file.exists():
                    break
                if self.daemon_process.returncode is not None:
                    self.state = "STOPPED"
                    self.logs.append("[PLAYIT] playitd se detuvo inesperadamente.")
                    return False
                await asyncio.sleep(0.2)

            subcomando = "attach" if self.config_file.exists() else "setup"
            cmd_cli = [
                str(ruta_cli),
                "--stdout",
                "--socket-path",
                str(self.socket_file),
                subcomando,
            ]
            try:
                self.process = await asyncio.create_subprocess_exec(
                    *cmd_cli,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    cwd=str(self.base_dir),
                )
            except Exception as e:
                self.logs.append(f"[PLAYIT] Error al iniciar playit-cli ({subcomando}): {e}")
                return False

            self._reader_task = asyncio.create_task(self._leer_salida_tunel())

            # Esperar brevemente a que playitd/playit-cli reporten RUNNING o WAITING_CLAIM
            for _ in range(12):
                if self.state != "STARTING":
                    break
                if self.daemon_process and self.daemon_process.returncode is not None:
                    break
                await asyncio.sleep(0.25)

            return True

    async def _leer_salida_tunel(self) -> None:
        """Lee la salida estándar del túnel para capturar URLs de vinculación y direcciones IP."""
        proc = self.process
        if not proc or not proc.stdout:
            return

        try:
            while True:
                line_bytes = await proc.stdout.readline()
                if not line_bytes:
                    break

                linea = line_bytes.decode("utf-8", errors="replace").rstrip("\r\n")
                linea_limpia = re.sub(r"\x1b\[[0-9;]*m", "", linea)
                await self._procesar_linea_playit(linea_limpia)
        except (asyncio.CancelledError, RuntimeError):
            pass
        finally:
            try:
                await proc.wait()
            except Exception:
                pass
            if self.process is proc:
                self.process = None
                # Si playitd sigue vivo con playit.toml, el túnel continúa activo aunque playit-cli termine
                if self.daemon_process and self.daemon_process.returncode is None:
                    if self.config_file.exists() and self.state in ("STARTING", "WAITING_CLAIM"):
                        self.state = "RUNNING"
                        self.claim_url = None
                        if not self.public_address and not self._refresh_attempted:
                            self._refresh_attempted = True
                            asyncio.create_task(self._refrescar_direccion_demorado())
                else:
                    self.state = "STOPPED"
                    self.logs.append("[PLAYIT] El proceso del túnel se detuvo.")

    async def _refrescar_direccion_demorado(self) -> None:
        """Espera unos segundos para consultar la lista de túneles si no apareció en stdout."""
        await asyncio.sleep(4.0)
        await self.refrescar_direccion_publica()

    async def refrescar_direccion_publica(self) -> Optional[str]:
        """Ejecuta 'playit tunnels list' para resolver la dirección pública asignada."""
        if not self.config_file.exists() or not self.ruta_binario.exists() or self._refreshing_addr:
            return self.public_address

        self._refreshing_addr = True
        try:
            proc = await asyncio.create_subprocess_exec(
                str(self.ruta_binario),
                "--socket-path",
                str(self.socket_file),
                "status",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(self.base_dir),
            )
            stdout, _ = await proc.communicate()
            salida = stdout.decode("utf-8", errors="replace").strip()
            for linea in salida.splitlines():
                m = re.search(r"([a-zA-Z0-9\-\.]+\.(?:ply\.gg|playit\.gg)(?::\d+)?)", linea)
                if m:
                    self.public_address = m.group(1)
                    self.state = "RUNNING"
                    return self.public_address
                m_ip = re.search(r"(\d{1,3}(?:\.\d{1,3}){3}:\d+)", linea)
                if m_ip and not m_ip.group(1).startswith("127.") and not m_ip.group(1).startswith("0."):
                    self.public_address = m_ip.group(1)
                    self.state = "RUNNING"
                    return self.public_address
        except Exception:
            pass
        finally:
            self._refreshing_addr = False

        return self.public_address

    async def detener(self) -> bool:
        """Detiene playit-cli y el demonio playitd."""
        async with self._lock:
            if self.state == "STOPPED" and not self.process and not self.daemon_process:
                return False

            self.state = "STOPPING"
            for tarea in (self._reader_task, self._daemon_reader_task):
                if tarea and not tarea.done():
                    tarea.cancel()
                    try:
                        await asyncio.wait_for(tarea, timeout=1.0)
                    except Exception:
                        pass
            self._reader_task = None
            self._daemon_reader_task = None

            for p in (self.process, self.daemon_process):
                if p and p.returncode is None:
                    try:
                        p.terminate()
                        await asyncio.wait_for(p.wait(), timeout=5.0)
                    except Exception:
                        try:
                            p.kill()
                        except Exception:
                            pass

            if self.socket_file.exists():
                try:
                    self.socket_file.unlink()
                except Exception:
                    pass

            self.state = "STOPPED"
            self.process = None
            self.daemon_process = None
            return True

    async def reiniciar_configuracion(self) -> bool:
        """Detiene el túnel y elimina playit.toml para permitir vincular un agente desde cero."""
        if self.state != "STOPPED" or self.process is not None or self.daemon_process is not None:
            await self.detener()

        async with self._lock:
            if self.config_file.exists():
                try:
                    self.config_file.unlink()
                except Exception:
                    pass
            self.claim_url = None
            self.public_address = None
            self._refresh_attempted = False
            self.state = "STOPPED"
            self.logs.clear()
            self.logs.append("[PLAYIT] Configuración reiniciada. Inicia el túnel para generar un nuevo enlace de vinculación.")
            return True

    def obtener_estado(self) -> dict:
        """Devuelve el estado estructurado del túnel para la API y el panel."""
        return {
            "state": self.state,
            "claim_url": self.claim_url,
            "public_address": self.public_address,
            "has_config": self.config_file.exists(),
            "recent_logs": list(self.logs)[-25:],
        }

    # Alias en inglés para compatibilidad
    ensure_binary_installed = asegurar_binario_instalado
    start = iniciar
    stop = detener
    reset_config = reiniciar_configuracion
    get_status = obtener_estado
    refresh_public_address = refrescar_direccion_publica
    _read_tunnel_output = _leer_salida_tunel
    _delayed_refresh_address = _refrescar_direccion_demorado
