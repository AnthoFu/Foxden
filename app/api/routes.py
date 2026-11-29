"""
Rutas de la API REST para el panel de administración de Foxden.
Provee endpoints para estado del servidor, consola, configuración, instalador,
túnel público de Playit y alertas de Discord.
"""

import os
from pathlib import Path
from typing import Dict, List, Optional
from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field

from app.core.auth import AuthManager
from app.core.config import ConfigManager
from app.core.discord import DiscordNotifier
from app.core.installer import ServerInstaller
from app.core.jdk import JdkManager
from app.core.modrinth import ModrinthClient
from app.core.mods import ModManager
from app.core.process import MinecraftProcess
from app.core.settings import SettingsManager
from app.core.tunnel import PlayitTunnelManager
from app.core.waterdog import WaterdogManager
from app.version import __version__

router = APIRouter(prefix="/api")


class CommandRequest(BaseModel):
    """Esquema de solicitud para ejecutar un comando en la consola de Minecraft."""
    command: str = Field(..., description="Comando para la consola de Minecraft")


class ConfigUpdateRequest(BaseModel):
    """Esquema de solicitud para actualizar la configuración de Foxden y server.properties."""
    properties: Dict[str, str] = Field(default_factory=dict)
    min_ram_gb: Optional[int] = Field(default=None, ge=1, le=64)
    max_ram_gb: Optional[int] = Field(default=None, ge=1, le=64)
    target_jar: Optional[str] = Field(default=None)
    installed_engine: Optional[str] = Field(default=None)
    selected_jdk: Optional[str] = Field(default=None)
    discord_enabled: Optional[bool] = Field(default=None)
    discord_webhook_url: Optional[str] = Field(default=None)
    discord_show_ip: Optional[bool] = Field(default=None)
    public_ip_alias: Optional[str] = Field(default=None)
    edition: Optional[str] = Field(default=None, description="java o bedrock")
    playit_nxs_token: Optional[str] = Field(default=None, description="Token NXS de Playit para WaterdogPE")
    playit_udp_address: Optional[str] = Field(default=None, description="Dirección UDP de Playit para WaterdogPE")


class DiscordTestRequest(BaseModel):
    """Esquema de solicitud para probar el envío de webhook a Discord."""
    webhook_url: Optional[str] = Field(default=None)
    show_ip: Optional[bool] = Field(default=None)


class AuthSetupRequest(BaseModel):
    """Esquema para registrar el administrador en el primer arranque."""
    username: str = Field(..., min_length=3, max_length=50, description="Nombre de usuario del administrador")
    password: str = Field(..., min_length=4, max_length=128, description="Contraseña del administrador")


class AuthLoginRequest(BaseModel):
    """Esquema para iniciar sesión."""
    username: str = Field(..., description="Nombre de usuario")
    password: str = Field(..., description="Contraseña")


class DownloadVersionRequest(BaseModel):
    """Esquema de solicitud para descargar e instalar una versión de Minecraft."""
    server_type: str = Field(default="vanilla", description="vanilla, fabric, forge, neoforge o bedrock")
    version: str = Field(..., description="Identificador de versión de Minecraft, ej. 26.2, 1.21.4")
    build: Optional[str] = Field(default=None, description="Compilación específica opcional (ej: 21.1.218)")


class ModToggleRequest(BaseModel):
    """Esquema de solicitud para activar o desactivar un mod."""
    filename: str = Field(..., description="Nombre del archivo mod, ej. jei-1.20.1.jar")
    enabled: bool = Field(..., description="True para activar, False para desactivar")


class ModrinthInstallRequest(BaseModel):
    """Esquema de solicitud para descargar e instalar un mod desde Modrinth."""
    project_id: str = Field(..., description="ID o slug del proyecto en Modrinth")
    version_id: Optional[str] = Field(default=None, description="ID específico de la versión a instalar")
    loader: Optional[str] = Field(default=None, description="Cargador (fabric, forge, neoforge)")
    game_version: Optional[str] = Field(default=None, description="Versión de Minecraft")
    install_dependencies: bool = Field(default=True, description="Instalar automáticamente dependencias requeridas")


def detectar_informacion_software(
    directorio_servidor: Path,
    archivo_objetivo: str,
    motor_instalado: Optional[str] = None,
) -> dict:
    """Detecta el motor y la configuración activa del servidor de Minecraft instalado."""
    tiene_run_sh = (directorio_servidor / "run.sh").exists()
    tiene_bedrock_linux = (directorio_servidor / "bedrock_server").exists()
    tiene_bedrock_win = (directorio_servidor / "bedrock_server.exe").exists()
    tiene_bedrock = tiene_bedrock_linux or tiene_bedrock_win
    tiene_objetivo = (directorio_servidor / archivo_objetivo).exists() if archivo_objetivo else False
    tiene_algun_jar = any(p.is_file() and not p.name.endswith("installer.jar") for p in directorio_servidor.glob("*.jar")) if directorio_servidor.exists() else False

    if not tiene_run_sh and not tiene_objetivo and not tiene_algun_jar and not tiene_bedrock:
        return {
            "name": "Sin motor instalado",
            "icon": "📦",
            "type": "none",
            "runner": "Ninguno",
            "description": "Aún no has instalado ningún motor de Minecraft. Ve a 'Versiones e Instalador' para descargar uno.",
        }

    motor = (motor_instalado or "").lower().strip()
    binario_bedrock_defecto = "bedrock_server.exe" if tiene_bedrock_win else "bedrock_server"

    # Si se conoce explícitamente el motor instalado, se respeta con máxima prioridad
    if motor == "bedrock":
        return {
            "name": "Minecraft Bedrock (BDS)",
            "icon": "🪨",
            "type": "bedrock",
            "runner": archivo_objetivo if archivo_objetivo else binario_bedrock_defecto,
            "description": "Servidor oficial nativo de Minecraft Bedrock Edition",
        }
    elif motor == "vanilla":
        return {
            "name": "Minecraft Vanilla (Oficial)",
            "icon": "🌱",
            "type": "vanilla",
            "runner": archivo_objetivo if archivo_objetivo else "server.jar",
            "description": "Servidor oficial de Mojang sin modificaciones",
        }
    elif motor == "neoforge":
        return {
            "name": "NeoForge",
            "icon": "🔥",
            "type": "neoforge",
            "runner": archivo_objetivo if archivo_objetivo else "run.sh",
            "description": "Servidor moderno para mods de NeoForge (ejecuta run.sh)",
        }
    elif motor == "fabric":
        return {
            "name": "Fabric Loader",
            "icon": "🧵",
            "type": "fabric",
            "runner": archivo_objetivo if archivo_objetivo else "server.jar",
            "description": "Servidor con soporte para mods de Fabric",
        }
    elif motor == "forge":
        return {
            "name": "Minecraft Forge",
            "icon": "🔨",
            "type": "forge",
            "runner": archivo_objetivo if archivo_objetivo else "run.sh",
            "description": "Servidor con soporte para mods de Forge (ejecuta run.sh)",
        }

    # Inferencia secundaria basada en el archivo_objetivo activo
    objetivo_minus = (archivo_objetivo or "").lower()

    if "bedrock_server" in objetivo_minus or (tiene_bedrock and not tiene_objetivo):
        return {
            "name": "Minecraft Bedrock (BDS)",
            "icon": "🪨",
            "type": "bedrock",
            "runner": archivo_objetivo if "bedrock_server" in objetivo_minus else binario_bedrock_defecto,
            "description": "Servidor oficial nativo de Minecraft Bedrock Edition",
        }

    if archivo_objetivo == "run.sh" or (tiene_run_sh and not tiene_objetivo):
        es_neoforge = False
        if (directorio_servidor / "run.sh").exists():
            try:
                contenido = (directorio_servidor / "run.sh").read_text(errors="ignore")
                if "neoforged" in contenido or "neoforge" in contenido:
                    es_neoforge = True
            except Exception:
                pass

        if es_neoforge:
            return {
                "name": "NeoForge",
                "icon": "🔥",
                "type": "neoforge",
                "runner": "run.sh",
                "description": "Servidor moderno para mods de NeoForge (ejecuta run.sh)",
            }
        return {
            "name": "Minecraft Forge",
            "icon": "🔨",
            "type": "forge",
            "runner": "run.sh",
            "description": "Servidor con soporte para mods de Forge (ejecuta run.sh)",
        }

    if "fabric" in objetivo_minus or (directorio_servidor / ".fabric").exists():
        return {
            "name": "Fabric Loader",
            "icon": "🧵",
            "type": "fabric",
            "runner": archivo_objetivo if archivo_objetivo else "server.jar",
            "description": "Servidor con soporte para mods de Fabric",
        }

    if "forge" in objetivo_minus:
        return {
            "name": "Minecraft Forge",
            "icon": "🔨",
            "type": "forge",
            "runner": archivo_objetivo,
            "description": "Servidor con soporte para mods de Forge",
        }

    if "neoforge" in objetivo_minus:
        return {
            "name": "NeoForge",
            "icon": "🔥",
            "type": "neoforge",
            "runner": archivo_objetivo,
            "description": "Servidor moderno para mods de NeoForge",
        }

    return {
        "name": "Minecraft Vanilla (Oficial)",
        "icon": "🌱",
        "type": "vanilla",
        "runner": archivo_objetivo if archivo_objetivo else "server.jar",
        "description": "Servidor oficial de Mojang sin modificaciones",
    }


# Alias en inglés para compatibilidad
detect_software_info = detectar_informacion_software


def configurar_rutas(
    enrutador_app: APIRouter,
    proceso: MinecraftProcess,
    config_mgr: ConfigManager,
    installer: ServerInstaller,
    tunnel_mgr: PlayitTunnelManager,
    settings_mgr: SettingsManager,
    discord_notifier: DiscordNotifier,
    mod_mgr: Optional[ModManager] = None,
    modrinth_client: Optional[ModrinthClient] = None,
    auth_mgr: Optional[AuthManager] = None,
) -> None:
    """Registra y enlaza todos los controladores de rutas REST de la aplicación."""
    gestor_jdk = JdkManager()
    gestor_waterdog = WaterdogManager(installer.server_dir, jdk_manager=gestor_jdk)
    gestor_waterdog.on_log = proceso._transmitir_registro

    @enrutador_app.get("/auth/status")
    async def obtener_estado_auth(request: Request):
        """Devuelve si se requiere configuración inicial de admin o si la sesión actual es válida."""
        if not auth_mgr:
            return {"setup_required": False, "authenticated": True, "username": "admin"}

        if not auth_mgr.esta_configurado():
            return {"setup_required": True, "authenticated": False, "username": None}

        auth_header = request.headers.get("Authorization", "")
        token = None
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
        elif request.query_params.get("token"):
            token = request.query_params.get("token")

        autenticado = auth_mgr.validar_token(token)
        usuario = auth_mgr.obtener_usuario_de_token(token) if autenticado else None
        return {
            "setup_required": False,
            "authenticated": autenticado,
            "username": usuario,
        }

    @enrutador_app.post("/auth/setup")
    async def configurar_primer_admin(solicitud: AuthSetupRequest):
        """Registra el administrador por primera vez y devuelve el token de sesión."""
        if not auth_mgr:
            raise HTTPException(status_code=400, detail="Módulo de autenticación no configurado.")
        try:
            token = auth_mgr.configurar_admin(solicitud.username, solicitud.password)
            return {
                "status": "success",
                "token": token,
                "username": solicitud.username.strip(),
            }
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e))

    @enrutador_app.post("/auth/login")
    async def iniciar_sesion(solicitud: AuthLoginRequest):
        """Autentica al administrador con usuario y contraseña y emite un token de sesión."""
        if not auth_mgr:
            return {"status": "success", "token": "dummy", "username": solicitud.username}
        if not auth_mgr.esta_configurado():
            raise HTTPException(status_code=400, detail="El administrador no ha sido configurado todavía.")

        if not auth_mgr.verificar_credenciales(solicitud.username, solicitud.password):
            raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos.")

        token = auth_mgr.crear_token(solicitud.username.strip())
        return {
            "status": "success",
            "token": token,
            "username": solicitud.username.strip(),
        }

    @enrutador_app.post("/auth/logout")
    async def cerrar_sesion(request: Request):
        """Invalida el token de sesión activo."""
        if auth_mgr:
            auth_header = request.headers.get("Authorization", "")
            token = None
            if auth_header.startswith("Bearer "):
                token = auth_header[7:].strip()
            elif request.query_params.get("token"):
                token = request.query_params.get("token")
            if token:
                auth_mgr.invalidar_token(token)
        return {"status": "success"}

    @enrutador_app.get("/status")
    async def obtener_estado():
        """Devuelve el estado completo y métricas de Foxden."""
        metricas = proceso.obtener_metricas()
        objetivo = settings_mgr.obtener("target_jar", "server.jar")
        motor = settings_mgr.obtener("installed_engine", "")
        metricas["target_jar"] = objetivo
        metricas["installed_engine"] = motor
        metricas["edition"] = settings_mgr.obtener("edition", "")
        metricas["min_ram_gb"] = settings_mgr.obtener("min_ram_gb", 2)
        metricas["max_ram_gb"] = settings_mgr.obtener("max_ram_gb", 4)
        metricas["software_info"] = detectar_informacion_software(
            installer.server_dir, objetivo, motor_instalado=motor
        )
        metricas["installed_version"] = settings_mgr.obtener("installed_version", "")
        metricas["is_installed"] = installer.esta_servidor_instalado()
        metricas["active_jdk"] = settings_mgr.obtener("selected_jdk", "auto")
        metricas["tunnel"] = tunnel_mgr.obtener_estado()
        metricas["discord_enabled"] = discord_notifier.enabled
        metricas["discord_configured"] = discord_notifier.esta_configurado()
        metricas["playit_nxs_configured"] = bool((settings_mgr.obtener("playit_nxs_token", "") or "").strip())
        metricas["waterdog_installed"] = gestor_waterdog.esta_instalado()
        metricas["app_version"] = __version__
        return metricas

    @enrutador_app.get("/version")
    async def obtener_version():
        """Devuelve la versión actual de la aplicación Foxden."""
        return {"version": __version__, "app": "Foxden"}

    @enrutador_app.get("/jdks")
    async def obtener_jdks():
        """Lista las versiones de JDK instaladas en el sistema."""
        instalados = gestor_jdk.listar_jdks_instalados()
        return {"jdks": instalados}

    @enrutador_app.get("/tunnel/status")
    async def obtener_estado_tunel():
        """Obtiene el estado actual del túnel Playit."""
        return tunnel_mgr.obtener_estado()

    @enrutador_app.post("/tunnel/start")
    async def iniciar_tunel():
        """Inicia el proceso del túnel de conexión pública."""
        exito = await tunnel_mgr.iniciar()
        if not exito and tunnel_mgr.state != "RUNNING":
            raise HTTPException(status_code=400, detail="No se pudo iniciar el túnel de Playit.")
        return {"status": "started", "tunnel": tunnel_mgr.obtener_estado()}

    @enrutador_app.post("/tunnel/stop")
    async def detener_tunel():
        """Detiene el túnel Playit."""
        exito = await tunnel_mgr.detener()
        if not exito:
            raise HTTPException(status_code=400, detail="El túnel no se encuentra en ejecución.")
        return {"status": "stopped", "tunnel": tunnel_mgr.obtener_estado()}

    @enrutador_app.post("/tunnel/reset")
    async def reiniciar_configuracion_tunel():
        """Detiene el túnel y elimina playit.toml para vincular un agente desde cero."""
        await tunnel_mgr.reiniciar_configuracion()
        return {"status": "reset", "tunnel": tunnel_mgr.obtener_estado()}

    @enrutador_app.post("/server/start")
    async def iniciar_servidor():
        """Inicia el servidor de Minecraft previa verificación de instalación y JDK (Java) o binario nativo (Bedrock)."""
        if not installer.esta_servidor_instalado():
            raise HTTPException(
                status_code=400,
                detail="Debes configurar e instalar al menos un motor de Minecraft desde la pestaña 'Versiones e Instalador' antes de iniciar el servidor.",
            )

        objetivo = settings_mgr.obtener("target_jar", "server.jar")
        motor_actual = (settings_mgr.obtener("installed_engine", "") or "").lower().strip()
        es_bedrock = motor_actual == "bedrock" or objetivo in ("bedrock_server", "bedrock_server.exe")

        if es_bedrock:
            bin_bedrock = objetivo if objetivo in ("bedrock_server", "bedrock_server.exe") else (
                "bedrock_server.exe" if (installer.server_dir / "bedrock_server.exe").exists() else "bedrock_server"
            )
            ruta_bin = installer.server_dir / bin_bedrock
            if not ruta_bin.exists():
                raise HTTPException(
                    status_code=400,
                    detail=f"No se encontró el ejecutable de Bedrock ({bin_bedrock}) en {installer.server_dir}.",
                )

            token_nxs = (settings_mgr.obtener("playit_nxs_token", "") or "").strip()
            udp_addr = (settings_mgr.obtener("playit_udp_address", "") or "").strip()
            usar_waterdog = bool(token_nxs and gestor_waterdog.esta_instalado())

            if usar_waterdog:
                config_mgr.actualizar_propiedades({
                    "server-ip": "127.0.0.1",
                    "server-port": "19142",
                    "server-portv6": "19143",
                    "server-udp-ports": "19142",
                    "transport": "nethernet",
                    "enable-lan-visibility": "false",
                    "online-mode": "false",
                })
                resumen_bd = config_mgr.obtener_resumen_ajustes(motor="bedrock")
                gestor_waterdog.generar_configuracion(
                    motd=resumen_bd.get("motd", "Servidor Bedrock Foxden"),
                    max_players=resumen_bd.get("max_players", 20),
                    nxs_token=token_nxs,
                    udp_address=udp_addr,
                )

            entorno = os.environ.copy()
            if os.name != "nt":
                ld_actual = entorno.get("LD_LIBRARY_PATH", "")
                entorno["LD_LIBRARY_PATH"] = f".:{ld_actual}" if ld_actual else "."
            proceso.launch_command = [str(ruta_bin)]
            info_jdk = {"name": "Nativo (Bedrock BDS + WaterdogPE)" if usar_waterdog else "Nativo (Bedrock BDS)", "major": 0, "path": str(ruta_bin)}
        else:
            usar_waterdog = False
            config_mgr.asegurar_eula_aceptado()

            min_ram = settings_mgr.obtener("min_ram_gb", 2)
            max_ram = settings_mgr.obtener("max_ram_gb", 4)
            version_instalada = settings_mgr.obtener("installed_version", "")

            # Seleccionar mejor JDK
            ruta_jdk_seleccionada = settings_mgr.obtener("selected_jdk")
            if ruta_jdk_seleccionada and ruta_jdk_seleccionada != "auto":
                jdks = gestor_jdk.listar_jdks_instalados()
                info_jdk = next((j for j in jdks if j["path"] == ruta_jdk_seleccionada), None)
                if not info_jdk:
                    info_jdk = gestor_jdk.obtener_mejor_jdk_para_version(version_instalada)
            else:
                info_jdk = gestor_jdk.obtener_mejor_jdk_para_version(version_instalada)

            bin_java = info_jdk.get("path", "java")
            entorno = gestor_jdk.construir_entorno_para_jdk(info_jdk)

            # Si el objetivo explícito es run.sh (Forge/NeoForge), invocar vía bash
            if objetivo == "run.sh":
                proceso.launch_command = ["bash", "run.sh"]
            else:
                proceso.launch_command = [
                    bin_java,
                    f"-Xms{min_ram}G",
                    f"-Xmx{max_ram}G",
                    "-jar",
                    objetivo,
                    "nogui",
                ]

        exito = await proceso.iniciar(env=entorno)
        if not exito:
            raise HTTPException(status_code=400, detail="No se pudo iniciar el servidor o ya está en ejecución.")
        if usar_waterdog:
            await gestor_waterdog.iniciar()
        return {"status": "started", "metrics": proceso.obtener_metricas(), "jdk_used": info_jdk}

    @enrutador_app.post("/server/stop")
    async def detener_servidor():
        """Detiene de forma limpia el servidor de Minecraft (y WaterdogPE si aplica)."""
        await gestor_waterdog.detener()
        exito = await proceso.detener()
        if not exito:
            raise HTTPException(status_code=400, detail="El servidor no está en ejecución.")
        return {"status": "stopped"}

    @enrutador_app.post("/server/restart")
    async def reiniciar_servidor():
        """Reinicia el servidor de Minecraft."""
        await gestor_waterdog.detener()
        exito = await proceso.reiniciar()
        if not exito:
            raise HTTPException(status_code=400, detail="Error al reiniciar el servidor.")
        motor_actual = (settings_mgr.obtener("installed_engine", "") or "").lower().strip()
        token_nxs = (settings_mgr.obtener("playit_nxs_token", "") or "").strip()
        if motor_actual == "bedrock" and token_nxs and gestor_waterdog.esta_instalado():
            await gestor_waterdog.iniciar()
        return {"status": "restarted"}

    @enrutador_app.post("/server/command")
    async def enviar_comando(solicitud: CommandRequest):
        """Envía un comando a la consola de Minecraft."""
        exito = await proceso.enviar_comando(solicitud.command)
        if not exito:
            raise HTTPException(status_code=400, detail="Error al enviar el comando. ¿El servidor está encendido?")
        return {"status": "command_sent"}

    @enrutador_app.get("/config")
    async def obtener_configuracion():
        """Devuelve la configuración consolidada del servidor y del panel."""
        todas_las_propiedades = config_mgr.leer_propiedades()
        objetivo = settings_mgr.obtener("target_jar", "server.jar")
        motor = settings_mgr.obtener("installed_engine", "")
        resumen = config_mgr.obtener_resumen_ajustes(motor=motor)
        return {
            "summary": resumen,
            "all_properties": todas_las_propiedades,
            "min_ram_gb": settings_mgr.obtener("min_ram_gb", 2),
            "max_ram_gb": settings_mgr.obtener("max_ram_gb", 4),
            "target_jar": objetivo,
            "installed_engine": motor,
            "edition": settings_mgr.obtener("edition", ""),
            "selected_jdk": settings_mgr.obtener("selected_jdk", "auto"),
            "discord_enabled": settings_mgr.obtener("discord_enabled", True),
            "discord_webhook_url": discord_notifier.webhook_url or "",
            "discord_show_ip": discord_notifier.show_ip,
            "public_ip_alias": settings_mgr.obtener("public_ip_alias", ""),
            "playit_nxs_token": settings_mgr.obtener("playit_nxs_token", ""),
            "playit_udp_address": settings_mgr.obtener("playit_udp_address", ""),
            "software_info": detectar_informacion_software(
                installer.server_dir, objetivo, motor_instalado=motor
            ),
            "tunnel": tunnel_mgr.obtener_estado(),
        }

    @enrutador_app.post("/config")
    async def actualizar_configuracion(solicitud: ConfigUpdateRequest):
        """Actualiza las propiedades de Minecraft y los ajustes globales de Foxden."""
        if solicitud.properties:
            config_mgr.actualizar_propiedades(solicitud.properties)

        actualizaciones = {}
        if solicitud.min_ram_gb is not None:
            actualizaciones["min_ram_gb"] = solicitud.min_ram_gb
        if solicitud.max_ram_gb is not None:
            actualizaciones["max_ram_gb"] = solicitud.max_ram_gb
        if solicitud.target_jar is not None:
            actualizaciones["target_jar"] = solicitud.target_jar
            jar_minus = solicitud.target_jar.lower()
            if jar_minus == "run.sh":
                es_neo = False
                if (installer.server_dir / "run.sh").exists():
                    try:
                        es_neo = "neoforged" in (installer.server_dir / "run.sh").read_text(errors="ignore")
                    except Exception:
                        pass
                actualizaciones["installed_engine"] = "neoforge" if es_neo else "forge"
            elif "forge" in jar_minus:
                actualizaciones["installed_engine"] = "forge"
            elif "fabric" in jar_minus:
                actualizaciones["installed_engine"] = "fabric"
            elif "neoforge" in jar_minus:
                actualizaciones["installed_engine"] = "neoforge"
            elif "bedrock_server" in jar_minus:
                actualizaciones["installed_engine"] = "bedrock"
                actualizaciones["edition"] = "bedrock"
            else:
                actualizaciones["installed_engine"] = "vanilla"

        if solicitud.installed_engine is not None:
            actualizaciones["installed_engine"] = solicitud.installed_engine.lower()

        if solicitud.edition is not None:
            edicion_limpia = solicitud.edition.lower().strip()
            if edicion_limpia in ("java", "bedrock"):
                actualizaciones["edition"] = edicion_limpia

        if solicitud.selected_jdk is not None:
            actualizaciones["selected_jdk"] = solicitud.selected_jdk
        if solicitud.discord_enabled is not None:
            actualizaciones["discord_enabled"] = solicitud.discord_enabled
            discord_notifier.enabled = solicitud.discord_enabled
        if solicitud.discord_webhook_url is not None:
            url_limpia = solicitud.discord_webhook_url.strip()
            actualizaciones["discord_webhook_url"] = url_limpia
            discord_notifier.webhook_url = url_limpia if url_limpia else None
        if solicitud.discord_show_ip is not None:
            actualizaciones["discord_show_ip"] = solicitud.discord_show_ip
            discord_notifier.show_ip = solicitud.discord_show_ip
        if solicitud.public_ip_alias is not None:
            actualizaciones["public_ip_alias"] = solicitud.public_ip_alias.strip()
        if solicitud.playit_nxs_token is not None:
            actualizaciones["playit_nxs_token"] = solicitud.playit_nxs_token.strip()
        if solicitud.playit_udp_address is not None:
            actualizaciones["playit_udp_address"] = solicitud.playit_udp_address.strip()

        if actualizaciones:
            settings_mgr.actualizar(actualizaciones)

        return {"status": "updated", "config": await obtener_configuracion()}

    @enrutador_app.post("/discord/test")
    async def probar_discord(solicitud: DiscordTestRequest):
        """Despacha un mensaje embebido de prueba a Discord."""
        url = (solicitud.webhook_url or discord_notifier.webhook_url or "").strip()
        if not url:
            raise HTTPException(status_code=400, detail="Debes ingresar la URL del Webhook de Discord.")

        if not (url.startswith("https://discord.com/api/webhooks/") or url.startswith("https://discordapp.com/api/webhooks/")):
            raise HTTPException(
                status_code=400,
                detail="La URL debe ser un webhook oficial de Discord (comenzar con https://discord.com/api/webhooks/...)",
            )

        ip = tunnel_mgr.public_address or settings_mgr.obtener("public_ip_alias") or "playit.tu-servidor.gg"
        objetivo = settings_mgr.obtener("target_jar", "server.jar")
        motor = settings_mgr.obtener("installed_engine", "")
        info = detectar_informacion_software(installer.server_dir, objetivo, motor_instalado=motor)
        tipo = info.get("type", "vanilla")
        exito = await discord_notifier.enviar_mensaje_prueba(
            ip_publica=ip,
            webhook_personalizado=url,
            mostrar_ip_personalizado=solicitud.show_ip,
            tipo_motor=tipo,
        )
        if not exito:
            raise HTTPException(
                status_code=400,
                detail="Discord rechazó la solicitud. Verifica que la URL del Webhook sea correcta y esté activa.",
            )

        return {"status": "success", "message": "¡Notificación de prueba enviada con éxito a Discord!"}

    @enrutador_app.get("/installer/versions")
    async def obtener_versiones(
        server_type: str = Query("vanilla", description="vanilla, fabric, forge, neoforge o bedrock"),
        include_snapshots: bool = Query(False, description="Incluir versiones experimentales (snapshots/preview)")
    ):
        """Devuelve el catálogo de versiones descargables para el cargador seleccionado."""
        versiones = await installer.obtener_versiones(tipo_servidor=server_type, incluir_snapshots=include_snapshots)
        return {"server_type": server_type, "versions": versiones}

    @enrutador_app.get("/installer/neoforge-builds")
    async def obtener_compilaciones_neoforge(
        mc_version: str = Query(..., description="Versión de Minecraft, ej: 1.21.1")
    ):
        """Devuelve todas las compilaciones oficiales publicadas de NeoForge para una versión de Minecraft."""
        builds = await installer.obtener_compilaciones_neoforge(mc_version)
        return {"mc_version": mc_version, "builds": builds}

    @enrutador_app.get("/installer/installed-jars")
    async def obtener_jars_instalados():
        """Devuelve los ejecutables instalados en el servidor."""
        jars = installer.listar_jars_instalados()
        return {"jars": jars}

    @enrutador_app.post("/installer/download")
    async def descargar_version(solicitud: DownloadVersionRequest):
        """Descarga e instala la versión solicitada."""
        try:
            archivo_objetivo = await installer.descargar_servidor(
                solicitud.server_type,
                solicitud.version,
                build=solicitud.build
            )
            motor = solicitud.server_type.lower()
            edicion = "bedrock" if motor == "bedrock" else "java"
            edicion_anterior = (settings_mgr.obtener("edition", "") or "").lower().strip()
            if not edicion_anterior:
                motor_anterior = (settings_mgr.obtener("installed_engine", "") or "").lower().strip()
                if motor_anterior == "bedrock":
                    edicion_anterior = "bedrock"
                elif motor_anterior:
                    edicion_anterior = "java"

            if edicion_anterior and edicion_anterior != edicion:
                await tunnel_mgr.reiniciar_configuracion()

            if motor != "bedrock":
                config_mgr.asegurar_eula_aceptado()
            else:
                # Las versiones recientes de BDS (1.26+) requieren transport=nethernet y puerto UDP 19132
                props_actuales = config_mgr.leer_propiedades()
                ajustes_bedrock = {}
                if props_actuales.get("transport") != "nethernet":
                    ajustes_bedrock["transport"] = "nethernet"
                if edicion_anterior == "java" or props_actuales.get("server-port") in (None, "", "25565"):
                    ajustes_bedrock["server-port"] = "19132"
                if ajustes_bedrock:
                    config_mgr.actualizar_propiedades(ajustes_bedrock)
            version_guardada = f"{solicitud.version} ({solicitud.build})" if solicitud.build else solicitud.version
            settings_mgr.actualizar({
                "target_jar": archivo_objetivo.name,
                "installed_version": version_guardada,
                "installed_engine": motor,
                "edition": edicion,
            })
            info_software = detectar_informacion_software(
                installer.server_dir,
                archivo_objetivo.name,
                motor_instalado=motor,
            )
            return {
                "status": "success",
                "message": f"{info_software['name']} ({version_guardada}) listo para iniciar",
                "target_jar": archivo_objetivo.name,
                "installed_version": version_guardada,
                "installed_engine": motor,
                "software_info": info_software,
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @enrutador_app.get("/mods")
    async def obtener_mods():
        """Lista todos los mods instalados en servidor_minecraft/mods/."""
        if not mod_mgr:
            return {"mods": [], "total": 0, "enabled_count": 0, "disabled_count": 0}
        mods = mod_mgr.listar_mods()
        activos = sum(1 for m in mods if m["enabled"])
        desactivados = len(mods) - activos
        return {
            "mods": mods,
            "total": len(mods),
            "enabled_count": activos,
            "disabled_count": desactivados,
        }

    @enrutador_app.post("/mods/upload")
    async def subir_mods(files: List[UploadFile] = File(...)):
        """Sube uno o varios archivos .jar o .zip de modpacks e instala los mods."""
        if not mod_mgr:
            raise HTTPException(status_code=500, detail="Gestor de mods no configurado.")

        resultados = []
        for archivo in files:
            nombre = archivo.filename or "mod.jar"
            contenido = await archivo.read()
            try:
                res = mod_mgr.instalar_archivo(contenido, nombre)
                resultados.append({"filename": nombre, "status": "success", "detail": res})
            except Exception as e:
                resultados.append({"filename": nombre, "status": "error", "error": str(e)})

        return {"uploaded": resultados, "mods": mod_mgr.listar_mods()}

    @enrutador_app.post("/mods/toggle")
    async def alternar_mod(solicitud: ModToggleRequest):
        """Activa o desactiva un mod (.jar <-> .jar.disabled)."""
        if not mod_mgr:
            raise HTTPException(status_code=500, detail="Gestor de mods no configurado.")
        try:
            res = mod_mgr.alternar_estado(solicitud.filename, solicitud.enabled)
            return {"status": "success", "mod": res}
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="El mod especificado no existe.")
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @enrutador_app.delete("/mods/{filename}")
    async def eliminar_mod(filename: str):
        """Elimina un archivo de mod del servidor."""
        if not mod_mgr:
            raise HTTPException(status_code=500, detail="Gestor de mods no configurado.")
        try:
            exito = mod_mgr.eliminar_mod(filename)
            if not exito:
                raise HTTPException(status_code=404, detail="El archivo no existe.")
            return {"status": "success", "message": f"Mod {filename} eliminado correctamente."}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @enrutador_app.get("/mods/modrinth/search")
    async def buscar_mods_modrinth(
        query: str = "",
        loader: Optional[str] = None,
        version: Optional[str] = None,
        sort: str = "relevance",
        offset: int = 0,
        limit: int = 20,
        server_only: bool = True,
    ):
        """Busca mods en Modrinth con filtros por cargador, versión de Minecraft y soporte de servidor."""
        if not modrinth_client:
            raise HTTPException(status_code=500, detail="Cliente de Modrinth no configurado.")
        try:
            return await modrinth_client.buscar_mods(
                query=query,
                loader=loader,
                version=version,
                solo_servidor=server_only,
                sort=sort,
                limit=limit,
                offset=offset,
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error consultando Modrinth: {str(e)}")

    @enrutador_app.get("/mods/modrinth/project/{project_id}/versions")
    async def obtener_versiones_modrinth(
        project_id: str,
        loader: Optional[str] = None,
        version: Optional[str] = None,
    ):
        """Obtiene las versiones disponibles de un mod en Modrinth."""
        if not modrinth_client:
            raise HTTPException(status_code=500, detail="Cliente de Modrinth no configurado.")
        try:
            return await modrinth_client.obtener_versiones(
                project_id_o_slug=project_id,
                loader=loader,
                version=version,
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Error obteniendo versiones de Modrinth: {str(e)}")

    @enrutador_app.post("/mods/modrinth/install")
    async def instalar_mod_modrinth(solicitud: ModrinthInstallRequest):
        """Descarga e instala un mod desde Modrinth con sus dependencias requeridas."""
        if not modrinth_client:
            raise HTTPException(status_code=500, detail="Cliente de Modrinth no configurado.")

        motor = solicitud.loader or settings_mgr.obtener("installed_engine", "")
        ver = solicitud.game_version or settings_mgr.obtener("installed_version", "")
        try:
            resultado = await modrinth_client.instalar_mod(
                project_id_o_slug=solicitud.project_id,
                version_id=solicitud.version_id,
                loader=motor,
                game_version=ver,
                instalar_dependencias=solicitud.install_dependencies,
            )
            mods_actualizados = mod_mgr.listar_mods() if mod_mgr else []
            return {
                "status": "success",
                "result": resultado,
                "mods": mods_actualizados,
            }
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"No se pudo instalar desde Modrinth: {str(e)}")


# Alias en inglés para compatibilidad
setup_routes = configurar_rutas
