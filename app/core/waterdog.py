"""
Gestor del proxy WaterdogPE para servidores Minecraft Bedrock (BDS) con Playit.gg NetherNet (NXS).
Se ejecuta únicamente cuando el motor activo es Bedrock y existe un token NXS configurado.
"""

import asyncio
from pathlib import Path
from typing import Callable, Optional

from app.core.jdk import JdkManager


class WaterdogManager:
    """Administra la configuración y ciclo de vida del proceso WaterdogPE."""

    def __init__(self, server_dir: Path, jdk_manager: Optional[JdkManager] = None) -> None:
        self.server_dir = Path(server_dir).resolve()
        self.waterdog_dir = self.server_dir / "waterdog"
        self.jar_path = self.waterdog_dir / "Waterdog.jar"
        self.config_path = self.waterdog_dir / "config.yml"
        self.jdk_manager = jdk_manager or JdkManager()
        self.process: Optional[asyncio.subprocess.Process] = None
        self._reader_task: Optional[asyncio.Task] = None
        self.on_log: Optional[Callable[[str], None]] = None

    def esta_instalado(self) -> bool:
        """Comprueba si Waterdog.jar está descargado en el subdirectorio waterdog."""
        return self.jar_path.exists()

    def generar_configuracion(
        self,
        motd: str = "Servidor Bedrock Foxden",
        max_players: int = 20,
        nxs_token: str = "",
        udp_address: str = "",
    ) -> Path:
        """Genera el archivo waterdog/config.yml para enlazar BDS local con Playit NetherNet (NXS)."""
        self.waterdog_dir.mkdir(parents=True, exist_ok=True)
        motd_seguro = (motd or "Servidor Bedrock Foxden").replace("'", "''")
        token_seguro = (nxs_token or "").strip().replace("'", "''")
        udp_limpio = (udp_address or "").strip()

        bloque_advertise = (
            f"  advertise_addresses:\n    - {udp_limpio}\n"
            if udp_limpio
            else ""
        )

        contenido = (
            "listener:\n"
            f"  motd: '{motd_seguro}'\n"
            f"  name: '{motd_seguro}'\n"
            "  priorities:\n"
            "    - vanilla\n"
            "  host: 0.0.0.0:19132\n"
            "  transport: nethernet\n"
            f"  max_players: {int(max_players)}\n"
            "servers:\n"
            "  vanilla:\n"
            "    address: 127.0.0.1:19142\n"
            "    public_address: 127.0.0.1:19142\n"
            "    server_type: nethernet\n"
            "nethernet:\n"
            "  webrtc_port: 0\n"
            f"{bloque_advertise}"
            "  signaling:\n"
            "    mode: nxs\n"
            "    stun-discovery: false\n"
            "    nxs:\n"
            f"      token: '{token_seguro}'\n"
            "      endpoint: https://nethernet.playit.gg\n"
            "online_mode: true\n"
            "upstream_encryption: true\n"
            "use_login_extras: false\n"
            "enable_edu_features: false\n"
        )
        self.config_path.write_text(contenido, encoding="utf-8")
        return self.config_path

    def _emitir_log(self, linea: str) -> None:
        if self.on_log:
            try:
                self.on_log(linea)
            except Exception:
                pass

    async def iniciar(self) -> bool:
        """Inicia Waterdog.jar con Java 17+ si no está ya en ejecución."""
        if not self.esta_instalado():
            self._emitir_log("[WATERDOG] No se encontró Waterdog.jar; reinstala Bedrock para descargarlo.")
            return False

        if self.process and self.process.returncode is None:
            return True

        info_jdk = self.jdk_manager.obtener_mejor_jdk_para_version("1.21.1")
        bin_java = info_jdk.get("path", "java")
        entorno = self.jdk_manager.construir_entorno_para_jdk(info_jdk)

        self._emitir_log(f"[WATERDOG] Iniciando proxy WaterdogPE con {bin_java}...")
        try:
            self.process = await asyncio.create_subprocess_exec(
                bin_java,
                "-Xms256M",
                "-Xmx512M",
                "-jar",
                "Waterdog.jar",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=str(self.waterdog_dir),
                env=entorno,
            )
        except Exception as e:
            self._emitir_log(f"[WATERDOG] Error al iniciar WaterdogPE: {e}")
            return False

        self._reader_task = asyncio.create_task(self._leer_salida())
        return True

    async def _leer_salida(self) -> None:
        if not self.process or not self.process.stdout:
            return
        try:
            while True:
                line_bytes = await self.process.stdout.readline()
                if not line_bytes:
                    break
                linea = line_bytes.decode("utf-8", errors="replace").rstrip("\r\n")
                self._emitir_log(f"[WATERDOG] {linea}")
        except (asyncio.CancelledError, RuntimeError):
            pass

    async def detener(self) -> bool:
        """Detiene el proceso WaterdogPE limpiamente."""
        if not self.process or self.process.returncode is not None:
            self.process = None
            return False

        self._emitir_log("[WATERDOG] Deteniendo proxy WaterdogPE...")
        try:
            if self.process.stdin:
                self.process.stdin.write(b"end\n")
                await self.process.stdin.drain()
            await asyncio.wait_for(self.process.wait(), timeout=6.0)
        except Exception:
            try:
                self.process.terminate()
                await asyncio.wait_for(self.process.wait(), timeout=3.0)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass

        if self._reader_task and not self._reader_task.done():
            self._reader_task.cancel()
        self._reader_task = None
        self.process = None
        return True
