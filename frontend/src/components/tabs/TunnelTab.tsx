import React, { useState, useEffect } from 'react';
import { Globe, Copy, Check, ExternalLink, Play, Square, Terminal, ShieldCheck, RotateCcw } from 'lucide-react';
import { api } from '../../services/api';
import { ServerStatus } from '../../types';

interface TunnelTabProps {
  status: ServerStatus | null;
  onRefresh: () => void;
}

export const TunnelTab: React.FC<TunnelTabProps> = ({ status, onRefresh }) => {
  const [loadingAction, setLoadingAction] = useState<boolean>(false);
  const [copied, setCopied] = useState<boolean>(false);
  const [customAlias, setCustomAlias] = useState<string>('');
  const [savingAlias, setSavingAlias] = useState<boolean>(false);
  const [nxsToken, setNxsToken] = useState<string>('');
  const [udpAddress, setUdpAddress] = useState<string>('');
  const [savingNxs, setSavingNxs] = useState<boolean>(false);
  const [nxsFeedback, setNxsFeedback] = useState<string | null>(null);

  const tunnel = status?.tunnel;
  const isBedrock = status?.installed_engine === 'bedrock' || status?.edition === 'bedrock' || status?.software_info?.type === 'bedrock';
  const tunnelState = tunnel?.state || 'STOPPED';
  const isRunning = tunnelState === 'RUNNING';
  const isWaitingClaim = tunnelState === 'WAITING_CLAIM';

  useEffect(() => {
    const saved = localStorage.getItem('foxden_playit_alias') || '';
    setCustomAlias(saved);
  }, []);

  useEffect(() => {
    if (!isBedrock) return;
    api.obtenerConfiguracion()
      .then((cfg) => {
        setNxsToken(cfg.playit_nxs_token || '');
        setUdpAddress(cfg.playit_udp_address || '');
      })
      .catch(() => {});
  }, [isBedrock]);

  const manejarGuardarNxs = async () => {
    setSavingNxs(true);
    setNxsFeedback(null);
    try {
      await api.actualizarConfiguracion({
        playit_nxs_token: nxsToken.trim(),
        playit_udp_address: udpAddress.trim(),
      });
      setNxsFeedback('✓ Token NXS guardado. Reinicia el servidor Bedrock para activar WaterdogPE.');
      onRefresh();
    } catch (err: any) {
      setNxsFeedback(`✗ Error: ${err.message}`);
    } finally {
      setSavingNxs(false);
    }
  };

  const manejarIniciarTunel = async () => {
    setLoadingAction(true);
    try {
      await api.iniciarTunel();
      onRefresh();
    } catch (err: any) {
      alert(`Error al iniciar túnel: ${err.message}`);
    } finally {
      setLoadingAction(false);
    }
  };

  const manejarDetenerTunel = async () => {
    setLoadingAction(true);
    try {
      await api.detenerTunel();
      onRefresh();
    } catch (err: any) {
      alert(`Error al detener túnel: ${err.message}`);
    } finally {
      setLoadingAction(false);
    }
  };

  const manejarReiniciarTunel = async () => {
    if (!window.confirm('Esto eliminará la configuración actual de Playit (playit.toml) para iniciar un agente y túnel desde cero. ¿Continuar?')) {
      return;
    }
    setLoadingAction(true);
    try {
      await api.reiniciarTunel();
      localStorage.removeItem('foxden_playit_alias');
      setCustomAlias('');
      onRefresh();
    } catch (err: any) {
      alert(`Error al reiniciar configuración de Playit: ${err.message}`);
    } finally {
      setLoadingAction(false);
    }
  };

  const direccionMostrada = tunnel?.public_address || customAlias;
  const [bedrockHost, bedrockPort] = (() => {
    if (!direccionMostrada) return ['', ''];
    const ultimoDosPuntos = direccionMostrada.lastIndexOf(':');
    if (ultimoDosPuntos > 0) {
      return [
        direccionMostrada.slice(0, ultimoDosPuntos),
        direccionMostrada.slice(ultimoDosPuntos + 1),
      ];
    }
    return [direccionMostrada, ''];
  })();

  const manejarCopiar = () => {
    if (!direccionMostrada) return;
    navigator.clipboard.writeText(direccionMostrada);
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  };

  const manejarGuardarAlias = () => {
    setSavingAlias(true);
    localStorage.setItem('foxden_playit_alias', customAlias.trim());
    setTimeout(() => setSavingAlias(false), 1500);
  };

  return (
    <div className="space-y-6 max-w-4xl mx-auto pb-12">
      {/* Tunnel Status Card */}
      <div className="bg-dark-800 border border-dark-700 rounded-xl p-6 shadow-md">
        <div className="border-b border-dark-700 pb-4 mb-6 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-lg font-bold text-white flex items-center gap-2">
              <Globe className="w-5 h-5 text-purple-400" />
              Conexión Pública (Túnel Playit.gg)
            </h2>
            <p className="text-xs text-slate-400 mt-1">
              Permite que tus amigos se conecten a tu servidor desde cualquier parte del mundo sin abrir puertos en tu router.
            </p>
            {isBedrock && (
              <div className="mt-2 inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-xs font-medium">
                🪨 Modo Bedrock: en tu panel de Playit.gg crea un túnel <strong>Minecraft Bedrock (NetherNet)</strong> apuntando al puerto <strong>19132</strong>.
              </div>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={manejarIniciarTunel}
              disabled={isRunning || loadingAction}
              className="flex items-center gap-1.5 px-4 py-2 bg-purple-600 hover:bg-purple-500 disabled:opacity-30 text-white rounded-lg text-xs font-semibold shadow transition-all active:scale-95"
            >
              <Play className="w-3.5 h-3.5 fill-white" />
              <span>Iniciar Túnel</span>
            </button>

            <button
              onClick={manejarDetenerTunel}
              disabled={!isRunning || loadingAction}
              className="flex items-center gap-1.5 px-3 py-2 bg-dark-700 hover:bg-dark-750 disabled:opacity-30 text-slate-300 rounded-lg text-xs font-semibold border border-dark-700 transition-all active:scale-95"
            >
              <Square className="w-3.5 h-3.5 fill-slate-300" />
              <span>Detener Túnel</span>
            </button>

            <button
              onClick={manejarReiniciarTunel}
              disabled={loadingAction}
              title="Borra playit.toml para desvincular el agente actual y crear uno nuevo desde cero"
              className="flex items-center gap-1.5 px-3 py-2 bg-rose-500/15 hover:bg-rose-500/25 disabled:opacity-30 text-rose-300 rounded-lg text-xs font-semibold border border-rose-500/30 transition-all active:scale-95"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>Reiniciar desde 0</span>
            </button>
          </div>
        </div>

        {/* State Banner */}
        <div
          className={`p-4 rounded-xl border flex items-center justify-between gap-4 mb-6 ${
            isRunning
              ? 'bg-emerald-500/10 border-emerald-500/30'
              : isWaitingClaim
              ? 'bg-amber-500/10 border-amber-500/30'
              : 'bg-dark-750 border-dark-700'
          }`}
        >
          <div className="flex items-center gap-3">
            <span
              className={`w-3 h-3 rounded-full ${
                isRunning
                  ? 'bg-emerald-400 animate-pulse'
                  : isWaitingClaim
                  ? 'bg-amber-400 animate-ping'
                  : 'bg-slate-500'
              }`}
            />
            <div>
              <span className="text-xs font-bold uppercase tracking-wider text-slate-300">Estado del Agente</span>
              <h4
                className={`text-sm font-bold ${
                  isRunning ? 'text-emerald-400' : isWaitingClaim ? 'text-amber-400' : 'text-slate-400'
                }`}
              >
                {isRunning
                  ? '🟢 Túnel Conectado y Transmitiendo'
                  : isWaitingClaim
                  ? '🟡 Esperando Vinculación en Playit.gg'
                  : '⚪ Túnel Detenido'}
              </h4>
            </div>
          </div>

          <div className="flex items-center gap-1.5 text-xs text-slate-400 font-medium">
            <ShieldCheck className="w-4 h-4 text-emerald-400" />
            <span>{isBedrock ? 'Túnel Bedrock (NetherNet / UDP)' : 'Encriptación TCP'}</span>
          </div>
        </div>

        {/* Waiting Claim Prompt */}
        {isWaitingClaim && tunnel?.claim_url && (
          <div className="bg-amber-500/15 border border-amber-500/40 rounded-xl p-5 mb-6 text-center space-y-3 animate-fadeIn">
            <h4 className="font-bold text-amber-300 text-sm">Vinculación de Cuenta Requerida (Solo la primera vez)</h4>
            <p className="text-xs text-slate-300 max-w-xl mx-auto">
              Haz clic en el botón a continuación para abrir playit.gg en una nueva pestaña y vincular este túnel con tu cuenta gratuita.
            </p>
            <a
              href={tunnel.claim_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-amber-500 hover:bg-amber-400 text-dark-950 font-bold text-xs shadow-lg transition-transform hover:scale-105 active:scale-95"
            >
              <span>Vincular en Playit.gg</span>
              <ExternalLink className="w-4 h-4" />
            </a>
          </div>
        )}

        {/* Address Card */}
        {isRunning && (
          <div className="bg-dark-750 border border-emerald-500/30 rounded-xl p-5 space-y-3">
            <div className="flex items-center justify-between text-xs font-bold text-emerald-400 tracking-wider">
              <span>{isBedrock ? 'IP / DIRECCIÓN Y PUERTO DE CONEXIÓN (BEDROCK)' : 'DIRECCIÓN PÚBLICA DE CONEXIÓN'}</span>
              <a
                href="https://playit.gg/account/tunnels?view=tunnel-type&sort=age"
                target="_blank"
                rel="noreferrer"
                className="text-xs font-medium text-slate-400 hover:text-white flex items-center gap-1"
              >
                <span>Administrar en playit.gg</span>
                <ExternalLink className="w-3 h-3" />
              </a>
            </div>

            {direccionMostrada ? (
              isBedrock ? (
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  <div className="sm:col-span-2 flex items-center gap-2 bg-dark-900 border border-dark-700 rounded-lg p-2">
                    <span className="text-[10px] font-bold uppercase text-slate-400 pl-2">IP / Host</span>
                    <span className="flex-1 font-mono text-sm font-bold text-sky-400 px-2 truncate select-all">
                      {bedrockHost}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard.writeText(bedrockHost);
                        setCopied(true);
                        setTimeout(() => setCopied(false), 2500);
                      }}
                      className="flex items-center gap-1 px-2.5 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-white rounded-md text-xs font-semibold"
                    >
                      {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                      <span>Copiar</span>
                    </button>
                  </div>
                  <div className="flex items-center justify-between gap-2 bg-dark-900 border border-dark-700 rounded-lg p-2 px-3">
                    <span className="text-[10px] font-bold uppercase text-slate-400">Puerto</span>
                    <span className="font-mono text-sm font-bold text-amber-300 select-all">
                      {bedrockPort || 'Ver en playit.gg'}
                    </span>
                  </div>
                </div>
              ) : (
              <div className="flex items-center gap-2 bg-dark-900 border border-dark-700 rounded-lg p-2">
                <span className="flex-1 font-mono text-base font-bold text-sky-400 px-3 truncate select-all">
                  {direccionMostrada}
                </span>
                <button
                  type="button"
                  onClick={manejarCopiar}
                  className="flex items-center gap-1.5 px-3 py-2 bg-emerald-600 hover:bg-emerald-500 active:scale-95 text-white rounded-lg text-xs font-semibold shadow transition-all"
                >
                  {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                  <span>{copied ? '¡Copiado!' : 'Copiar'}</span>
                </button>
              </div>
              )
            ) : (
              <div className="p-4 bg-dark-900/60 rounded-lg border border-dark-700 text-center space-y-2">
                <p className="text-xs text-slate-300">
                  El túnel está activo. Puedes consultar tu dirección pública en el panel de playit.gg:
                </p>
                <a
                  href="https://playit.gg/account/tunnels?view=tunnel-type&sort=age"
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 text-xs text-purple-400 hover:text-purple-300 font-semibold"
                >
                  <span>Abrir Tunnels en Playit.gg</span>
                  <ExternalLink className="w-3.5 h-3.5" />
                </a>
              </div>
            )}
            <p className="text-[11px] text-slate-400">
              {isBedrock ? (
                <>
                  👉 En Minecraft Bedrock (teléfono/consola/PC), entra a <strong>Jugar &gt; Servidores &gt; Añadir servidor</strong> e ingresa la IP/Host y el Puerto asignado por Playit.gg (si no aparece el puerto aquí, cópialo de <code>playit.gg/account/tunnels</code>).
                </>
              ) : (
                <>
                  👉 Comparte esta dirección con tus amigos para que se conecten desde: <strong>Minecraft &gt; Multijugador &gt; Conexión Directa</strong>.
                </>
              )}
            </p>
          </div>
        )}

        {/* WaterdogPE + Playit NXS Config (Bedrock) */}
        {isBedrock && (
          <div className="mt-6 pt-5 border-t border-dark-700 space-y-3">
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-emerald-400">
                Configuración WaterdogPE + Playit NetherNet (NXS)
              </label>
              <p className="text-xs text-slate-400 mt-1">
                En tu túnel de Playit.gg haz clic en <strong>Configuration help → WaterdogPE → Show token</strong> y pega aquí tu token NXS y tu dirección UDP de juego:
              </p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-[11px] font-semibold text-slate-300 mb-1">Token NXS (nxs.token)</label>
                <input
                  type="password"
                  value={nxsToken}
                  onChange={(e) => setNxsToken(e.target.value)}
                  placeholder="Pega aquí el token NXS de Playit..."
                  className="w-full bg-dark-900 border border-dark-700 rounded-lg px-3 py-2 text-xs text-slate-100 font-mono focus:outline-none focus:border-emerald-500"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-300 mb-1">Dirección UDP de juego (Opcional)</label>
                <input
                  type="text"
                  value={udpAddress}
                  onChange={(e) => setUdpAddress(e.target.value)}
                  placeholder="ej. 147.185.221.220:24897"
                  className="w-full bg-dark-900 border border-dark-700 rounded-lg px-3 py-2 text-xs text-slate-100 font-mono focus:outline-none focus:border-emerald-500"
                />
              </div>
            </div>
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs text-emerald-300">{nxsFeedback || ''}</span>
              <button
                type="button"
                onClick={manejarGuardarNxs}
                disabled={savingNxs}
                className="px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg text-xs font-semibold transition-colors disabled:opacity-50"
              >
                {savingNxs ? 'Guardando...' : 'Guardar Token NXS'}
              </button>
            </div>
          </div>
        )}

        {/* Custom Alias Config */}
        <div className="mt-6 pt-5 border-t border-dark-700">
          <label className="block text-xs font-semibold uppercase tracking-wider text-slate-300 mb-1.5">
            Guardar Alias o Dominio de Playit (Opcional)
          </label>
          <p className="text-xs text-slate-400 mb-2">
            Pega aquí la dirección fija que configuraste en Playit para tenerla siempre visible en este panel:
          </p>
          <div className="flex gap-2">
            <input
              type="text"
              value={customAlias}
              onChange={(e) => setCustomAlias(e.target.value)}
              placeholder="ejemplo: mi-servidor.gl.joinmc.link"
              className="flex-1 bg-dark-900 border border-dark-700 rounded-lg px-3.5 py-2 text-xs text-slate-100 font-mono focus:outline-none focus:border-fox-500"
            />
            <button
              type="button"
              onClick={manejarGuardarAlias}
              className="px-4 py-2 bg-dark-700 hover:bg-dark-750 text-slate-200 rounded-lg text-xs font-semibold border border-dark-700"
            >
              {savingAlias ? '✓ Guardado' : 'Guardar'}
            </button>
          </div>
        </div>

        {/* Background Logs */}
        {tunnel?.logs && tunnel.logs.length > 0 && (
          <details className="mt-5 border border-dark-700 rounded-lg bg-dark-900/40 text-xs">
            <summary className="p-3 font-semibold text-slate-400 hover:text-slate-200 cursor-pointer flex items-center gap-2 select-none">
              <Terminal className="w-4 h-4 text-purple-400" />
              <span>Ver registros del agente Playit</span>
            </summary>
            <div className="p-4 border-t border-dark-700 font-mono text-[11px] text-slate-400 max-h-48 overflow-y-auto space-y-1 bg-dark-950">
              {tunnel.logs.map((log, i) => (
                <div key={i}>{log}</div>
              ))}
            </div>
          </details>
        )}
      </div>
    </div>
  );
};
