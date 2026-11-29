"""
Pruebas unitarias para el soporte de instalación de Minecraft Bedrock (BDS) en ServerInstaller.
"""

import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from app.core.config import ConfigManager
from app.core.installer import ServerInstaller
from app.core.process import MinecraftProcess
from app.core.tunnel import PlayitTunnelManager
from app.core.waterdog import WaterdogManager
from app.api.routes import detectar_informacion_software


class TestBedrockInstaller(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.server_dir = Path(self.temp_dir.name) / "servidor_minecraft"
        self.server_dir.mkdir(parents=True, exist_ok=True)
        self.installer = ServerInstaller(server_dir=self.server_dir)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_extraer_version_bedrock(self) -> None:
        url = "https://www.minecraft.net/bedrockdedicatedserver/bin-linux/bedrock-server-1.26.66.1.zip"
        self.assertEqual(ServerInstaller._extraer_version_bedrock(url), "1.26.66.1")
        self.assertEqual(ServerInstaller._extraer_version_bedrock("https://example.com/other.zip"), "latest")

    async def test_obtener_versiones_bedrock(self) -> None:
        enlaces_mock = [
            {
                "downloadType": "serverBedrockWindows",
                "downloadUrl": "https://www.minecraft.net/bedrockdedicatedserver/bin-win/bedrock-server-1.26.66.1.zip",
            },
            {
                "downloadType": "serverBedrockLinux",
                "downloadUrl": "https://www.minecraft.net/bedrockdedicatedserver/bin-linux/bedrock-server-1.26.66.1.zip",
            },
            {
                "downloadType": "serverBedrockPreviewWindows",
                "downloadUrl": "https://www.minecraft.net/bedrockdedicatedserver/bin-win-preview/bedrock-server-1.26.70.26.zip",
            },
            {
                "downloadType": "serverBedrockPreviewLinux",
                "downloadUrl": "https://www.minecraft.net/bedrockdedicatedserver/bin-linux-preview/bedrock-server-1.26.70.26.zip",
            },
        ]

        with patch.object(self.installer, "obtener_enlaces_bedrock", new=AsyncMock(return_value=enlaces_mock)):
            estables = await self.installer.obtener_versiones("bedrock", incluir_snapshots=False)
            self.assertEqual(estables, ["1.26.66.1"])

            con_preview = await self.installer.obtener_versiones("bedrock", incluir_snapshots=True)
            self.assertEqual(con_preview, ["1.26.66.1", "1.26.70.26 (Preview)"])

    def test_extraer_zip_bedrock_preserva_config_y_mundos(self) -> None:
        ruta_props = self.server_dir / "server.properties"
        ruta_props.write_text("server-name=Mi Mundo\n", encoding="utf-8")

        ruta_mundo = self.server_dir / "worlds" / "Bedrock level" / "level.dat"
        ruta_mundo.parent.mkdir(parents=True, exist_ok=True)
        ruta_mundo.write_bytes(b"ORIGINAL_WORLD")

        ruta_zip = self.server_dir / "test_bedrock.zip"
        with zipfile.ZipFile(ruta_zip, "w") as zf:
            zf.writestr("bedrock_server", "BINARIO")
            zf.writestr("server.properties", "server-name=Default\n")
            zf.writestr("worlds/Bedrock level/level.dat", b"OVERWRITE")
            zf.writestr("behavior_packs/vanilla/manifest.json", "{}")

        self.installer._extraer_zip_bedrock(ruta_zip)

        self.assertEqual(ruta_props.read_text(encoding="utf-8"), "server-name=Mi Mundo\n")
        self.assertEqual(ruta_mundo.read_bytes(), b"ORIGINAL_WORLD")
        self.assertTrue((self.server_dir / "bedrock_server").exists())
        self.assertTrue((self.server_dir / "behavior_packs" / "vanilla" / "manifest.json").exists())

    def test_extraer_zip_bedrock_bloquea_zip_slip(self) -> None:
        ruta_zip = self.server_dir / "malicioso.zip"
        with zipfile.ZipFile(ruta_zip, "w") as zf:
            zf.writestr("../escape.txt", "malicioso")

        with self.assertRaises(RuntimeError):
            self.installer._extraer_zip_bedrock(ruta_zip)

    def test_deteccion_instalacion_y_listado_bedrock(self) -> None:
        self.assertFalse(self.installer.esta_servidor_instalado())
        (self.server_dir / "bedrock_server").write_text("bin", encoding="utf-8")
        self.assertTrue(self.installer.esta_servidor_instalado())
        self.assertIn("bedrock_server", self.installer.listar_jars_instalados())

    def test_deteccion_software_bedrock(self) -> None:
        (self.server_dir / "bedrock_server").write_text("bin", encoding="utf-8")
        info = detectar_informacion_software(self.server_dir, "bedrock_server", motor_instalado="bedrock")
        self.assertEqual(info["type"], "bedrock")
        self.assertEqual(info["runner"], "bedrock_server")

        info_inferida = detectar_informacion_software(self.server_dir, "bedrock_server")
        self.assertEqual(info_inferida["type"], "bedrock")

    def test_senal_servidor_listo_bedrock_y_java(self) -> None:
        self.assertTrue(MinecraftProcess._es_linea_servidor_listo("[2026-11-29 12:00:00:000 INFO] Server started."))
        self.assertTrue(MinecraftProcess._es_linea_servidor_listo('[12:00:00 INFO]: Done (2.341s)! For help, type "help"'))
        self.assertFalse(MinecraftProcess._es_linea_servidor_listo("[INFO] Starting Server"))

    def test_config_manager_resumen_bedrock(self) -> None:
        cfg = ConfigManager(server_dir=self.server_dir)
        cfg.actualizar_propiedades({
            "server-name": "Foxden Bedrock",
            "server-port": "19132",
            "server-portv6": "19133",
            "allow-list": "true",
            "allow-cheats": "true",
            "max-players": "15",
        })
        resumen = cfg.obtener_resumen_ajustes(motor="bedrock")
        self.assertEqual(resumen["motd"], "Foxden Bedrock")
        self.assertEqual(resumen["server_port"], 19132)
        self.assertEqual(resumen["server_portv6"], 19133)
        self.assertTrue(resumen["white_list"])
        self.assertTrue(resumen["allow_cheats"])
        self.assertEqual(resumen["max_players"], 15)

    async def test_tunnel_reiniciar_configuracion(self) -> None:
        tun = PlayitTunnelManager(base_dir=self.server_dir.parent)
        tun.config_file.write_text('secret_key = "vieja"\n', encoding="utf-8")
        tun.public_address = "vieja.joinmc.link"
        tun.claim_url = "https://playit.gg/claim/old"

        exito = await tun.reiniciar_configuracion()
        self.assertTrue(exito)
        self.assertFalse(tun.config_file.exists())
        self.assertIsNone(tun.public_address)
        self.assertIsNone(tun.claim_url)
        self.assertEqual(tun.state, "STOPPED")

    async def test_tunnel_procesar_lineas_playit_v2(self) -> None:
        tun = PlayitTunnelManager(base_dir=self.server_dir.parent)
        await tun._procesar_linea_playit("Visit https://playit.gg/claim/abc123XYZ to claim")
        self.assertEqual(tun.state, "WAITING_CLAIM")
        self.assertEqual(tun.claim_url, "https://playit.gg/claim/abc123XYZ")

        await tun._procesar_linea_playit("INFO playitd::daemon: playit connected; tunnels loaded tunnel_count=1")
        self.assertEqual(tun.state, "RUNNING")
        self.assertIsNone(tun.claim_url)

        await tun._procesar_linea_playit("woody-elegant.tun.ply.gg:19132 => 127.0.0.1:19132")
        self.assertEqual(tun.public_address, "woody-elegant.tun.ply.gg:19132")

    def test_waterdog_generar_configuracion_nxs(self) -> None:
        wd = WaterdogManager(server_dir=self.server_dir)
        ruta_cfg = wd.generar_configuracion(
            motd="Foxden Bedrock",
            max_players=12,
            nxs_token="tok_secreto_123",
            udp_address="147.185.221.220:24897",
        )
        self.assertTrue(ruta_cfg.exists())
        contenido = ruta_cfg.read_text(encoding="utf-8")
        self.assertIn("address: 127.0.0.1:19142", contenido)
        self.assertIn("mode: nxs", contenido)
        self.assertIn("token: 'tok_secreto_123'", contenido)
        self.assertIn("147.185.221.220:24897", contenido)
        self.assertIn("endpoint: https://nethernet.playit.gg", contenido)


if __name__ == "__main__":
    unittest.main()
