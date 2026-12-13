/* Observatorio JJ · Macro — aplicación estática (sin servidor). */
'use strict';
const C = {s1:'#338ced', s2:'#e76624', s3:'#00a888', s4:'#d28e05', s5:'#e24d8b', s6:'#0aac23', s7:'#9887ef', s8:'#eb6263',
  txt:'#efefef', txt2:'#9c9c9c', borde:'#2f343a', sup:'#191c20', bajo:'#338ced', medio:'#6b6b6b', alto:'#eb6263'};
const PALETA = [C.s1, C.s2, C.s3, C.s4, C.s5, C.s6, C.s7, C.s8];
const app = document.getElementById('app');
const cache = {};
let CAT = null, graficos = [];

const fmt = (v, d = 2) => v == null || Number.isNaN(v) ? '—' : Number(v).toLocaleString('es-ES', {maximumFractionDigits: d, minimumFractionDigits: Math.abs(v) >= 1000 ? 0 : Math.min(d, 2)});
const fecha = s => s ? new Date(s + 'T00:00:00').toLocaleDateString('es-ES', {year: 'numeric', month: 'short', day: 'numeric'}) : '—';
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
async function json(ruta) {
  if (!cache[ruta]) cache[ruta] = fetch('data/' + ruta, {cache: 'no-cache'}).then(r => { if (!r.ok) throw new Error(ruta + ': ' + r.status); return r.json(); });
  return cache[ruta];
}
const serie = id => json('series/' + id + '.json');
const meta = id => CAT.series.find(s => s.id === id);
function nivelRiesgo(x) { return x == null ? '' : x >= 0.66 ? 'alto' : x >= 0.33 ? 'medio' : 'bajo'; }
function barra(x) { return x == null ? '—' : `<span class="barra" title="${fmt(x, 2)}"><i style="left:calc(${(x * 100).toFixed(1)}% - 2px)"></i></span> ${fmt(x, 2)}`; }
function colorRiesgo(x) { // divergente azul → gris → rojo
  const mix = (a, b, t) => '#' + [0, 2, 4].map(i => Math.round(parseInt(a.substr(i + 1, 2), 16) * (1 - t) + parseInt(b.substr(i + 1, 2), 16) * t).toString(16).padStart(2, '0')).join('');
  return x < 0.5 ? mix(C.bajo, C.medio, x / 0.5) : mix(C.medio, C.alto, (x - 0.5) / 0.5);
}

/* ---------- transformaciones ---------- */
function aMensual(d) { // media mensual
  const m = new Map();
  d.f.forEach((f, i) => { const k = f.slice(0, 7); const o = m.get(k) || [0, 0]; o[0] += d.v[i]; o[1]++; m.set(k, o); });
  const f = [...m.keys()]; return {f: f.map(k => k + '-01'), v: f.map(k => m.get(k)[0] / m.get(k)[1])};
}
function frecuencia(d) {
  if (d.f.length < 3) return 'm';
  const n = d.f.length, dias = (new Date(d.f[n - 1]) - new Date(d.f[Math.max(0, n - 13)])) / 864e5 / Math.min(12, n - 1);
  return dias < 4 ? 'd' : dias < 10 ? 's' : dias < 45 ? 'm' : dias < 120 ? 't' : 'a';
}
function transformar(d, modo) {
  if (modo === 'nivel') return d;
  const fr = frecuencia(d);
  const base = (fr === 'd' || fr === 's') ? aMensual(d) : d;
  const k = modo === 'yoy' ? ({m: 12, t: 4, a: 1, d: 12, s: 12}[fr]) : 1;
  const f = [], v = [];
  for (let i = k; i < base.v.length; i++) {
    const a = base.v[i - k]; if (a == null || a === 0) continue;
    f.push(base.f[i]); v.push(modo === 'dif' ? base.v[i] - a : (base.v[i] / a - 1) * 100);
  }
  return {f, v};
}

/* ---------- gráficos ---------- */
let RECESIONES = null;
async function recesiones() {
  if (RECESIONES) return RECESIONES;
  try {
    const d = await serie('USREC'); const out = []; let ini = null;
    d.f.forEach((f, i) => { if (d.v[i] === 1 && !ini) ini = f; if (d.v[i] !== 1 && ini) { out.push([ini, d.f[i - 1]]); ini = null; } });
    if (ini) out.push([ini, d.f[d.f.length - 1]]);
    RECESIONES = out;
  } catch (e) { RECESIONES = []; }
  return RECESIONES;
}
function limpiarGraficos() { graficos.forEach(g => g.dispose()); graficos = []; }
window.addEventListener('resize', () => graficos.forEach(g => g.resize()));

async function lineas(el, lista, op = {}) {
  // lista: [{nombre, d:{f,v}, color}] — siempre un único eje Y
  const rec = op.sinRecesiones ? [] : await recesiones();
  const g = echarts.init(el, null, {renderer: 'canvas'}); graficos.push(g);
  const ini = lista.reduce((m, s) => s.d.f.length && s.d.f[0] < m ? s.d.f[0] : m, '9999');
  const series = lista.map((s, i) => ({
    name: s.nombre, type: 'line', showSymbol: false, sampling: 'lttb', lineStyle: {width: 2}, color: s.color || PALETA[i],
    data: s.d.f.map((f, j) => [f, s.d.v[j]]), step: s.step || false,
    areaStyle: s.area ? {opacity: .15} : undefined,
    markArea: i === 0 && rec.length ? {silent: true, itemStyle: {color: 'rgba(160,160,160,0.13)'},
      data: rec.filter(r => r[1] >= ini).map(r => [{xAxis: r[0]}, {xAxis: r[1]}])} : undefined,
    markLine: i === 0 && op.lineas ? {silent: true, symbol: 'none', lineStyle: {color: C.txt2, type: 'dashed'}, label: {color: C.txt2, formatter: '{b}'},
      data: op.lineas.map(l => ({yAxis: l.y, name: l.n}))} : undefined,
  }));
  const n = lista.length;
  g.setOption({
    backgroundColor: 'transparent', textStyle: {color: C.txt2},
    grid: {left: 60, right: 24, top: n > 1 ? 40 : 18, bottom: 64},
    legend: n > 1 ? {top: 6, textStyle: {color: C.txt}, icon: 'roundRect'} : undefined,
    tooltip: {trigger: 'axis', axisPointer: {type: 'cross', label: {backgroundColor: '#333'}}, backgroundColor: '#22262b', borderColor: C.borde, textStyle: {color: C.txt},
      valueFormatter: v => fmt(v, op.dec ?? 2) + (op.sufijo || '')},
    xAxis: {type: 'time', axisLine: {lineStyle: {color: C.borde}}, splitLine: {show: false}},
    yAxis: {type: op.log ? 'log' : 'value', scale: !op.cero, min: op.min, max: op.max, axisLine: {show: false}, splitLine: {lineStyle: {color: '#262a2f'}},
      axisLabel: {formatter: v => fmt(v, 2)}},
    dataZoom: [{type: 'inside', start: op.inicio ?? 0, end: 100}, {type: 'slider', height: 22, bottom: 12, borderColor: C.borde, textStyle: {color: C.txt2},
      fillerColor: 'rgba(51,140,237,0.15)', start: op.inicio ?? 0, end: 100}],
    series,
  });
  return g;
}
function zoomRango(g, d, anyos) {
  if (!anyos) { g.dispatchAction({type: 'dataZoom', start: 0, end: 100}); return; }
  const fin = new Date(d.f[d.f.length - 1]); const ini = new Date(fin); ini.setFullYear(fin.getFullYear() - anyos);
  g.dispatchAction({type: 'dataZoom', startValue: ini.getTime(), endValue: fin.getTime()});
}

/* ---------- páginas ---------- */
const rutas = {};
rutas[''] = async () => {
  const p = await json('paneles.json');
  const nov = await json('novedades.json').catch(() => []);
  const rec = p.recesion, liq = p.liquidez;
  const claves = ['UNRATE', 'CPIAUCSL', 'PCEPILFE', 'DFF', 'DGS10', 'T10Y3M', 'calc_liquidez_neta', 'BAA10Y', 'VIXCLS', 'DTWEXBGS', 'EZ_HICP', 'BCE_DFR'];
  const tarjetas = claves.map(id => meta(id)).filter(m => m && m.ok).map(m => {
    const fila = p.indicadores.find(x => x.id === m.id);
    const yo = m.trans === 'yoy' && fila;
    return `<div class="tarjeta enlace" onclick="location.hash='#/grafico/${m.id}'"><h3>${esc(m.nombre)}</h3>
      <div class="cifra">${yo ? fmt(fila.valor, 1) + ' %' : fmt(m.valor, 2)}</div>
      <div class="nota">${yo ? 'interanual' : esc(m.unidad)} · ${fecha(yo ? fila.fecha : m.ultima)}${fila && fila.percentil != null ? ` · percentil histórico ${fmt(fila.percentil * 100, 0)}` : ''}</div></div>`;
  }).join('');
  app.innerHTML = `<h1>Panel macro</h1>
  <p class="sub">Resumen diario con datos oficiales y públicos. Las puntuaciones de riesgo son <b>métricas propias</b> (0 = condiciones muy holgadas en su historia, 1 = las más parecidas a los peores momentos históricos); su método está en <a href="#/metodologia">Metodología</a>.</p>
  <div class="rejilla">
    <div class="tarjeta enlace" onclick="location.hash='#/recesion'"><h3>Riesgo de recesión (propio)</h3><div class="cifra">${fmt(rec?.total, 2)}</div><div class="nota">${barra(rec?.total)} · datos a ${fecha(rec?.fecha)}</div></div>
    <div class="tarjeta enlace" onclick="location.hash='#/liquidez'"><h3>Riesgo de liquidez (propio)</h3><div class="cifra">${fmt(liq?.total, 2)}</div><div class="nota">${barra(liq?.total)} · datos a ${fecha(liq?.fecha)}</div></div>
    <div class="tarjeta enlace" onclick="location.hash='#/calendario'"><h3>Datos nuevos (últimos 7 días)</h3><div class="cifra">${nov.filter(n => (Date.now() - new Date(n.detectado)) / 864e5 <= 7).length}</div><div class="nota">publicaciones detectadas por el observatorio</div></div>
  </div>
  <h2>Indicadores clave</h2><div class="rejilla">${tarjetas}</div>
  <h2>Riesgo de recesión propio y recesiones NBER (sombreado)</h2><div id="g1" class="grafico bajo"></div>`;
  const h = await json('riesgo_recesion.json');
  lineas(document.getElementById('g1'), [{nombre: 'Riesgo de recesión', d: h.total, color: C.s8}], {min: 0, max: 1, lineas: [{y: .5, n: ''}]});
};

async function paginaRiesgo(clave, fichero, titulo, intro) {
  const p = await json('paneles.json'); const r = p[clave]; const h = await json(fichero);
  if (!r) { app.innerHTML = `<h1>${titulo}</h1><div class="aviso">Panel no disponible en esta actualización.</div>`; return; }
  const cats = Object.entries(r.categorias);
  let html = `<h1>${titulo}</h1><p class="sub">${intro}</p>
  <div class="rejilla"><div class="tarjeta"><h3>Puntuación total</h3><div class="cifra">${fmt(r.total, 2)}</div><div class="nota">${barra(r.total)} · ${fecha(r.fecha)}</div></div>
  ${cats.map(([k, c]) => `<div class="tarjeta"><h3>${esc(c.nombre)}</h3><div class="cifra" style="font-size:26px">${fmt(c.valor, 2)}</div><div class="nota">${barra(c.valor)} · ${c.n} indicadores</div></div>`).join('')}</div>
  <h2>Historia de la puntuación (sombreado = recesiones NBER)</h2>
  <div class="controles" id="selcat"><button class="activo" data-k="total">Total</button>${cats.map(([k, c]) => `<button data-k="${k}">${esc(c.nombre)}</button>`).join('')}</div>
  <div id="g1" class="grafico"></div>
  <h2>Indicadores que la componen</h2><div class="desplaza"><table><thead><tr><th>Indicador</th><th>Categoría</th><th class="num">Último valor</th><th>Fecha</th><th>Riesgo (percentil)</th><th>Sentido</th></tr></thead><tbody>
  ${r.indicadores.map(i => `<tr><td>${esc(i.nombre)}</td><td>${esc(r.categorias[i.categoria]?.nombre)}</td><td class="num">${fmt(i.valor, 2)}</td><td>${fecha(i.fecha)}</td><td>${barra(i.riesgo)}</td><td class="nota">${i.sentido}</td></tr>`).join('')}
  </tbody></table></div>`;
  if (r.contraste) {
    html += `<h2>Contraste histórico (¿avisó antes de cada recesión?)</h2>
    <p class="sub">Media de la puntuación total en toda la historia: <b>${fmt(r.contraste.media_global, 2)}</b>. Meses por encima de 0,6: ${fmt(r.contraste.pct_meses_sobre_0_6, 1)} %. Cada fila: puntuación en los 12 meses previos al inicio de la recesión (calculada sin datos del futuro).</p>
    <table><thead><tr><th>Inicio recesión NBER</th><th class="num">Media 12 meses previos</th><th class="num">Máximo 12 meses previos</th></tr></thead><tbody>
    ${r.contraste.recesiones.slice().reverse().map(x => `<tr><td>${fecha(x.recesion)}</td><td class="num">${fmt(x.media_12m_previos, 2)}</td><td class="num">${fmt(x.max_12m_previos, 2)}</td></tr>`).join('')}</tbody></table>`;
  }
  app.innerHTML = html;
  let g = await lineas(document.getElementById('g1'), [{nombre: 'Total', d: h.total, color: C.s8}], {min: 0, max: 1, lineas: [{y: .5, n: ''}]});
  document.querySelectorAll('#selcat button').forEach(b => b.onclick = async () => {
    document.querySelectorAll('#selcat button').forEach(x => x.classList.toggle('activo', x === b));
    g.dispose(); graficos = graficos.filter(x => x !== g);
    const k = b.dataset.k; const d = k === 'total' ? h.total : h.categorias[k];
    g = await lineas(document.getElementById('g1'), [{nombre: b.textContent, d, color: k === 'total' ? C.s8 : C.s1}], {min: 0, max: 1, lineas: [{y: .5, n: ''}]});
  });
  return r;
}
rutas['recesion'] = () => paginaRiesgo('recesion', 'riesgo_recesion.json', 'Riesgo de recesión (métrica propia)',
  'Cada indicador se convierte en un percentil de 0 a 1 frente a toda su historia anterior (sin mirar al futuro), orientado para que 1 sea lo más parecido a condiciones de recesión. Las categorías promedian sus indicadores y el total promedia las categorías. Referencias externas: <a href="#/grafico/RECPROUSM156N">probabilidad suavizada de recesión</a>, <a href="#/grafico/SAHMREALTIME">regla de Sahm</a>, <a href="#/grafico/JHGDPBRINDX">indicador de Hamilton</a>.');
rutas['liquidez'] = async () => {
  await paginaRiesgo('liquidez', 'riesgo_liquidez.json', 'Riesgo de liquidez (métrica propia)',
    'Mide si la liquidez se está endureciendo (cerca de 1) o es abundante (cerca de 0): liquidez neta de la Fed, oferta monetaria, condiciones financieras, tipo real y dólar. Mismo método de percentiles que el panel de recesión.');
  const div = document.createElement('div');
  div.innerHTML = `<h2>Liquidez neta de la Fed (activos − TGA − ON RRP)</h2><div id="g2" class="grafico"></div>
    <h2>M2 EE. UU. + zona euro en dólares, variación interanual</h2><div id="g3" class="grafico bajo"></div>`;
  app.appendChild(div);
  try { lineas(document.getElementById('g2'), [{nombre: 'Liquidez neta', d: await serie('calc_liquidez_neta')}], {sufijo: ' mm$', dec: 0}); } catch (e) { }
  try { lineas(document.getElementById('g3'), [{nombre: 'M2 EE. UU. + zona euro', d: transformar(await serie('calc_m2_eeuu_ez'), 'yoy'), color: C.s3}], {sufijo: ' %', lineas: [{y: 0, n: ''}]}); } catch (e) { }
};

rutas['indicadores'] = async () => {
  const p = await json('paneles.json'); let filas = p.indicadores.slice(); let orden = {k: 'percentil', dir: -1};
  const cats = Object.fromEntries(CAT.categorias);
  app.innerHTML = `<h1>Panel de indicadores</h1><p class="sub">Todas las series con al menos 2 años de datos. "Percentil" = posición del último dato dentro de toda su historia (0 = mínimo histórico, 1 = máximo). No es una señal de compra o venta: describe dónde estamos frente al pasado.</p>
  <div class="controles"><input type="search" id="q" placeholder="Buscar indicador…"><select id="c"><option value="">Todas las categorías</option>${CAT.categorias.map(([k, n]) => `<option value="${k}">${n}</option>`).join('')}</select></div>
  <div class="desplaza"><table><thead><tr>
  <th data-k="nombre">Indicador</th><th data-k="cat">Categoría</th><th class="num" data-k="valor">Último</th><th data-k="medida">Medida</th><th data-k="fecha">Fecha</th><th class="num" data-k="hace_1a">Hace 1 año</th><th data-k="percentil">Percentil histórico</th><th class="num" data-k="min">Mín.</th><th class="num" data-k="max">Máx.</th><th data-k="desde">Desde</th></tr></thead><tbody id="tb"></tbody></table></div>`;
  const pinta = () => {
    const q = document.getElementById('q').value.toLowerCase(), c = document.getElementById('c').value;
    const v = filas.filter(f => (!q || f.nombre.toLowerCase().includes(q) || f.id.toLowerCase().includes(q)) && (!c || f.cat === c))
      .sort((a, b) => (a[orden.k] > b[orden.k] ? 1 : a[orden.k] < b[orden.k] ? -1 : 0) * orden.dir);
    document.getElementById('tb').innerHTML = v.map(f => `<tr><td><a href="#/grafico/${f.id}">${esc(f.nombre)}</a></td><td class="nota">${esc(cats[f.cat] || f.cat)}</td><td class="num">${fmt(f.valor, 2)}</td><td class="nota">${esc(f.medida)}</td><td>${fecha(f.fecha)}</td><td class="num">${fmt(f.hace_1a, 2)}</td><td>${barra(f.percentil)}</td><td class="num">${fmt(f.min, 2)}</td><td class="num">${fmt(f.max, 2)}</td><td>${(f.desde || '').slice(0, 4)}</td></tr>`).join('');
  };
  document.getElementById('q').oninput = pinta; document.getElementById('c').onchange = pinta;
  document.querySelectorAll('th[data-k]').forEach(th => th.onclick = () => { orden = {k: th.dataset.k, dir: orden.k === th.dataset.k ? -orden.dir : 1}; pinta(); });
  pinta();
};

rutas['calendario'] = async () => {
  const nov = await json('novedades.json').catch(() => []);
  const ult = CAT.series.filter(s => s.ok).sort((a, b) => a.ultima < b.ultima ? 1 : -1);
  const grupos = {}; nov.forEach(n => (grupos[n.detectado] = grupos[n.detectado] || []).push(n));
  app.innerHTML = `<h1>Calendario y novedades</h1>
  <p class="sub">Cada día, al actualizar, el observatorio compara la última fecha de cada serie con la del día anterior: si cambia, es un dato nuevo publicado. Así se construye un registro propio de publicaciones.</p>
  <div class="aviso">Próximas publicaciones con fecha oficial: pendiente (requiere una clave gratuita de la API de FRED; se añadirá en un paso posterior).</div>
  <h2>Datos nuevos detectados</h2>
  ${Object.keys(grupos).length ? Object.entries(grupos).map(([d, l]) => `<h3>${fecha(d)}</h3><table><tbody>${l.map(n => `<tr><td><a href="#/grafico/${n.id}">${esc(n.nombre)}</a></td><td>periodo ${fecha(n.periodo)}</td><td class="num">${fmt(n.valor, 2)}</td><td class="nota">${esc(n.unidad)}</td></tr>`).join('')}</tbody></table>`).join('') : '<p class="nota">Aún no hay novedades registradas: el registro empieza con la segunda actualización diaria.</p>'}
  <h2>Último dato disponible de cada serie</h2>
  <div class="desplaza"><table><thead><tr><th>Serie</th><th>Último periodo</th><th class="num">Valor</th><th>Unidad</th><th>Fuente</th></tr></thead><tbody>
  ${ult.map(s => `<tr><td><a href="#/grafico/${s.id}">${esc(s.nombre)}</a></td><td>${fecha(s.ultima)}</td><td class="num">${fmt(s.valor, 2)}</td><td class="nota">${esc(s.unidad)}</td><td class="nota">${s.fuente.toUpperCase()}</td></tr>`).join('')}</tbody></table></div>`;
};

rutas['graficos'] = async (arg) => {
  app.innerHTML = `<h1>Biblioteca de gráficos</h1><p class="sub">${CAT.series.filter(s => s.ok).length} series con su historia completa. Pulsa una para ver el gráfico, cambiar la transformación o descargar los datos.</p>
  <div class="controles"><input type="search" id="q" placeholder="Buscar (p. ej. paro, IPC, M2, bono)…"><select id="c"><option value="">Todas las categorías</option>${CAT.categorias.map(([k, n]) => `<option value="${k}" ${arg === k ? 'selected' : ''}>${n}</option>`).join('')}</select></div><div id="lista"></div>`;
  const pinta = () => {
    const q = document.getElementById('q').value.toLowerCase(), c = document.getElementById('c').value;
    document.getElementById('lista').innerHTML = CAT.categorias.filter(([k]) => !c || k === c).map(([k, n]) => {
      const l = CAT.series.filter(s => s.cat === k && (!q || s.nombre.toLowerCase().includes(q) || s.id.toLowerCase().includes(q)));
      return l.length ? `<h2>${n}</h2><div class="lista-series">${l.map(s => s.ok ? `<a href="#/grafico/${s.id}">${esc(s.nombre)}<div class="nota">${fmt(s.valor, 2)} ${esc(s.unidad)} · ${fecha(s.ultima)} · desde ${s.inicio.slice(0, 4)}</div></a>` : `<a class="nd">${esc(s.nombre)}<div class="nota">no disponible hoy (${esc(s.error || '')})</div></a>`).join('')}</div>` : '';
    }).join('');
  };
  document.getElementById('q').oninput = pinta; document.getElementById('c').onchange = pinta; pinta();
};

rutas['grafico'] = async (id) => {
  const m = meta(id);
  if (!m || !m.ok) { app.innerHTML = `<h1>${esc(m?.nombre || id)}</h1><div class="aviso">Serie no disponible en esta actualización.</div>`; return; }
  const d = await serie(id);
  let modo = m.trans === 'yoy' ? 'yoy' : 'nivel', log = false, rango = 0;
  const fuente = m.fuente === 'fred' ? `<a href="https://fred.stlouisfed.org/series/${m.codigo}" target="_blank" rel="noopener">FRED: ${m.codigo}</a>` :
    m.fuente === 'ecb_empalme' ? `BCE: ${esc(m.codigo.replace('|', ' + '))}` : m.fuente === 'ecb' ? `<a href="https://data.ecb.europa.eu/data/datasets/${m.codigo.split('/')[0]}/${m.codigo.replace('/', '.')}" target="_blank" rel="noopener">BCE: ${m.codigo}</a>` :
    m.fuente === 'oecd' ? 'OCDE (CLI, amplitud ajustada)' : m.fuente === 'eurostat' ? `Eurostat: ${esc(m.codigo)}` : 'Cálculo propio';
  app.innerHTML = `<p class="nota"><a href="#/graficos/${m.cat}">← ${esc(Object.fromEntries(CAT.categorias)[m.cat])}</a></p><h1>${esc(m.nombre)}</h1>
  <p class="sub">${esc(m.unidad)} · ${fecha(m.inicio)} – ${fecha(m.ultima)} · último: <b>${fmt(m.valor, 3)}</b> · Fuente: ${fuente}${m.nota ? '<br>' + esc(m.nota) : ''}</p>
  <div class="controles">
    <span class="nota">Transformación:</span><button data-m="nivel">Nivel</button><button data-m="yoy">Interanual %</button><button data-m="mom">Var. periodo %</button><button data-m="dif">Diferencia periodo</button>
    <span class="nota" style="margin-left:12px">Rango:</span><button data-r="1">1a</button><button data-r="5">5a</button><button data-r="10">10a</button><button data-r="25">25a</button><button data-r="0">Todo</button>
    <button id="log">Escala log.</button><button id="csv">Descargar CSV</button></div>
  <div id="g1" class="grafico" style="height:480px"></div><p class="nota">Zonas sombreadas: recesiones de EE. UU. según el NBER.</p>`;
  let g;
  const dibuja = async () => {
    if (g) { g.dispose(); graficos = graficos.filter(x => x !== g); }
    const t = transformar(d, modo);
    document.querySelectorAll('[data-m]').forEach(b => b.classList.toggle('activo', b.dataset.m === modo));
    document.getElementById('log').classList.toggle('activo', log);
    g = await lineas(document.getElementById('g1'), [{nombre: m.nombre, d: t, area: false}], {log: log && modo === 'nivel', sufijo: modo === 'yoy' || modo === 'mom' ? ' %' : '', lineas: modo !== 'nivel' ? [{y: 0, n: ''}] : undefined});
    if (rango) zoomRango(g, t, rango);
  };
  document.querySelectorAll('[data-m]').forEach(b => b.onclick = () => { modo = b.dataset.m; dibuja(); });
  document.querySelectorAll('[data-r]').forEach(b => b.onclick = () => { rango = +b.dataset.r; document.querySelectorAll('[data-r]').forEach(x => x.classList.toggle('activo', x === b)); zoomRango(g, transformar(d, modo), rango); });
  document.getElementById('log').onclick = () => { log = !log; dibuja(); };
  document.getElementById('csv').onclick = () => {
    const t = transformar(d, modo); const txt = 'fecha;valor\n' + t.f.map((f, i) => f + ';' + String(t.v[i]).replace('.', ',')).join('\n');
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([txt], {type: 'text/csv'})); a.download = `${id}_${modo}.csv`; a.click();
  };
  dibuja();
};

rutas['curva'] = async () => {
  const c = await json('curva.json');
  const nombres = {T10Y3M: '10 años − 3 meses (diario)', T10Y2Y: '10 años − 2 años (diario)', calc_10a_3m_mensual: '10 años − 3 meses (mensual, desde 1953)'};
  const inv = Object.entries(c.inversiones);
  app.innerHTML = `<h1>Curva de tipos del Tesoro de EE. UU.</h1><p class="sub">Rentabilidades a vencimiento constante (FRED). Una curva invertida (corto plazo por encima del largo) ha precedido a la mayoría de recesiones de EE. UU.; la tabla de episodios lo muestra con datos.</p>
  <div id="g1" class="grafico"></div>
  <h2>Estado de los diferenciales</h2><div class="rejilla">${inv.map(([k, v]) => `<div class="tarjeta enlace" onclick="location.hash='#/grafico/${k}'"><h3>${nombres[k]}</h3><div class="cifra" style="font-size:26px">${fmt(v.valor, 2)} p.p.</div>
    <div class="nota">${v.invertida ? '<span class="etiqueta alto">Invertida</span>' : '<span class="etiqueta bajo">No invertida</span>'} desde ${fecha(v.desde)} (${fmt(v.dias_en_estado, 0)} días) · dato ${fecha(v.fecha)}</div></div>`).join('')}</div>
  ${inv.map(([k, v]) => `<h2>Episodios de inversión: ${nombres[k]}</h2><div class="desplaza"><table><thead><tr><th>Inicio</th><th>Fin</th><th class="num">Días</th><th class="num">Mínimo (p.p.)</th><th>Inicio de recesión NBER en los 30 meses siguientes</th></tr></thead><tbody>
    ${v.episodios.map(e => `<tr><td>${fecha(e.inicio)}</td><td>${e.fin ? fecha(e.fin) : 'en curso'}</td><td class="num">${fmt(e.dias, 0)}</td><td class="num">${fmt(e.minimo, 2)}</td><td>${e.recesion_inicio_en_30m ? fecha(e.recesion_inicio_en_30m) : '<span class="nota">ninguna</span>'}</td></tr>`).join('')}</tbody></table></div>`).join('')}`;
  const g = echarts.init(document.getElementById('g1')); graficos.push(g);
  const ent = Object.entries(c.curva.fechas);
  g.setOption({backgroundColor: 'transparent', textStyle: {color: C.txt2}, legend: {top: 6, textStyle: {color: C.txt}},
    tooltip: {trigger: 'axis', backgroundColor: '#22262b', borderColor: C.borde, textStyle: {color: C.txt}, valueFormatter: v => fmt(v, 2) + ' %'},
    grid: {left: 50, right: 24, top: 44, bottom: 36},
    xAxis: {type: 'category', data: c.curva.plazos, axisLine: {lineStyle: {color: C.borde}}},
    yAxis: {type: 'value', scale: true, splitLine: {lineStyle: {color: '#262a2f'}}, axisLabel: {formatter: '{value} %'}},
    series: ent.map(([k, v], i) => ({name: `${k} (${fecha(v.fecha)})`, type: 'line', data: v.valores, symbolSize: 8, lineStyle: {width: i ? 1.5 : 3, type: i ? 'dashed' : 'solid'}, color: PALETA[i], connectNulls: true}))});
};

rutas['mapas'] = async (arg) => {
  const mapas = CAT.mapas.concat([{id: 'eeuu_paro', nombre: 'EE. UU.: tasa de paro por estado'}, {id: 'eeuu_sahm', nombre: 'EE. UU.: regla de Sahm por estado (propia)'}]);
  const id = arg || 'wb_pib_crec';
  app.innerHTML = `<h1>Mapas</h1><p class="sub">Mundo: Banco Mundial (datos anuales observados) y FMI (base WEO; los años más recientes pueden ser estimaciones del propio FMI). EE. UU.: BLS vía FRED, mensual.</p>
  <div class="controles"><select id="sel">${mapas.map(m => `<option value="${m.id}" ${m.id === id ? 'selected' : ''}>${esc(m.nombre)}</option>`).join('')}</select>
  <input type="range" id="per" style="min-width:300px"><b id="perl"></b></div>
  <div id="g1" class="grafico" style="height:520px"></div><h2>Clasificación</h2><div id="tabla" class="desplaza"></div>`;
  document.getElementById('sel').onchange = e => location.hash = '#/mapas/' + e.target.value;
  const eeuu = id.startsWith('eeuu');
  let d; try { d = await json('mapas/' + id + '.json'); } catch (e) { app.insertAdjacentHTML('beforeend', '<div class="aviso">Mapa no disponible en esta actualización.</div>'); return; }
  const geo = await (await fetch(eeuu ? 'vendor/eeuu.geo.json' : 'vendor/mundo.geo.json')).json();
  if (!echarts.getMap(eeuu ? 'eeuu' : 'mundo')) echarts.registerMap(eeuu ? 'eeuu' : 'mundo', geo);
  const nombreDe = Object.fromEntries(geo.features.map(f => [eeuu ? f.properties.st : f.properties.iso3, f.properties.name]));
  let periodos, valores;
  if (eeuu) { periodos = d.fechas; valores = i => Object.entries(d.valores).map(([k, v]) => [k, v[i]]); }
  else { const s = new Set(); Object.values(d.panel).forEach(p => Object.keys(p).forEach(a => s.add(+a))); periodos = [...s].sort(); valores = i => Object.entries(d.panel).map(([k, p]) => [k, p[periodos[i]]]); }
  // último periodo con al menos un 60 % de cobertura
  let idx = periodos.length - 1; const total = eeuu ? 51 : Object.keys(d.panel).length;
  while (idx > 0 && valores(idx).filter(x => x[1] != null).length < 0.6 * total) idx--;
  const r = document.getElementById('per'); r.min = 0; r.max = periodos.length - 1; r.value = idx;
  const g = echarts.init(document.getElementById('g1')); graficos.push(g);
  const pinta = () => {
    const i = +r.value; document.getElementById('perl').textContent = eeuu ? fecha(periodos[i]).replace(/^\d+ /, '') : periodos[i];
    const v = valores(i).filter(x => x[1] != null && nombreDe[x[0]]);
    const nums = v.map(x => x[1]).sort((a, b) => a - b); const q = p => nums[Math.floor(p * (nums.length - 1))];
    const diverge = nums[0] < 0 && nums[nums.length - 1] > 0;
    g.setOption({backgroundColor: 'transparent', tooltip: {trigger: 'item', backgroundColor: '#22262b', borderColor: C.borde, textStyle: {color: C.txt}, formatter: p => `${esc(p.name)}: ${p.value == null || isNaN(p.value) ? 'sin dato' : fmt(p.value, 2) + ' ' + (d.unidad || '')}`},
      visualMap: {min: diverge ? -Math.max(-q(.05), q(.95)) : q(.05), max: diverge ? Math.max(-q(.05), q(.95)) : q(.95), calculable: true, left: 16, bottom: 20, textStyle: {color: C.txt2},
        inRange: {color: diverge ? ['#e76624', '#383838', '#338ced'] : ['#cce3fd', '#6aabf1', '#2370cd', '#0e3d7e']}},
      series: [{type: 'map', map: eeuu ? 'eeuu' : 'mundo', roam: true, nameProperty: 'name', itemStyle: {areaColor: '#2a2e33', borderColor: '#111417', borderWidth: .5},
        emphasis: {label: {show: false}, itemStyle: {areaColor: '#00a888'}},
        data: v.map(x => ({name: nombreDe[x[0]], value: x[1]}))}]}, true);
    document.getElementById('tabla').innerHTML = `<table><thead><tr><th>#</th><th>${eeuu ? 'Estado' : 'País'}</th><th class="num">${esc(d.unidad || '')}</th></tr></thead><tbody>${v.sort((a, b) => b[1] - a[1]).map((x, j) => `<tr><td>${j + 1}</td><td>${esc(nombreDe[x[0]])}</td><td class="num">${fmt(x[1], 2)}</td></tr>`).join('')}</tbody></table>`;
  };
  r.oninput = pinta; pinta();
};

rutas['sp500'] = async () => {
  const t = await json('tablas.json');
  const ids = [['sp_cape', 'CAPE de Shiller'], ['sp_riesgo', 'Riesgo S&P 500 (propio, 0-1)'], ['sp_ecy', 'Rendimiento de exceso CAPE'], ['sp_prima_riesgo', 'Prima de riesgo simple'], ['sp_div_yield', 'Rentabilidad por dividendo'], ['sp_per', 'PER']];
  const disp = ids.filter(([id]) => meta(id)?.ok);
  app.innerHTML = `<h1>Estadísticas del S&P 500</h1><p class="sub">Datos mensuales de Robert Shiller (Yale) desde 1871. Precios medios mensuales: las caídas y subidas calculadas con ellos son algo menores que con cierres diarios.</p>
  ${disp.length ? '' : '<div class="aviso">Los datos de Shiller no se han podido descargar en esta actualización.</div>'}
  <div class="dos">${disp.map(([id, n], i) => `<div><h3><a href="#/grafico/${id}">${n}</a></h3><div id="sp${i}" class="grafico bajo"></div></div>`).join('')}</div>
  ${t.sp_bajistas ? `<h2>Mercados bajistas (caída ≥ 20 % con precios medios mensuales)</h2><div class="desplaza"><table><thead><tr><th>Máximo</th><th>Mínimo</th><th class="num">Caída</th><th class="num">Meses de caída</th><th>Recupera el máximo</th><th class="num">Subida hasta el siguiente máximo previo a bajista</th></tr></thead><tbody>
  ${t.sp_bajistas.map(b => `<tr><td>${fecha(b.pico)}</td><td>${fecha(b.valle)}</td><td class="num">${fmt(b.caida, 1)} %</td><td class="num">${b.meses_caida}</td><td>${b.recuperado ? fecha(b.recuperado) : 'no / en curso'}</td><td class="num">${b.subida_siguiente == null ? '—' : fmt(b.subida_siguiente, 1) + ' %'}</td></tr>`).join('')}</tbody></table></div>` : ''}
  ${t.sp_tras_inversion ? `<h2>S&P 500 tras la inversión de la curva 10a − 3m (mensual)</h2><div class="desplaza"><table><thead><tr><th>Mes de inversión</th><th class="num">6 meses</th><th class="num">12 meses</th><th class="num">18 meses</th><th class="num">24 meses</th><th class="num">Hasta el mínimo (36 m)</th><th>Fecha del mínimo</th></tr></thead><tbody>
  ${t.sp_tras_inversion.map(b => `<tr><td>${fecha(b.inversion)}</td>${['roi_6m', 'roi_12m', 'roi_18m', 'roi_24m', 'hasta_minimo'].map(k => `<td class="num">${b[k] == null ? '—' : fmt(b[k], 1) + ' %'}</td>`).join('')}<td>${fecha(b.fecha_minimo)}</td></tr>`).join('')}</tbody></table></div>` : ''}
  ${t.sp_roi_anual ? `<h2>Rentabilidad por año natural (precio, sin dividendos)</h2><div id="roi" class="grafico bajo"></div>` : ''}`;
  for (let i = 0; i < disp.length; i++) {
    const [id] = disp[i];
    lineas(document.getElementById('sp' + i), [{nombre: meta(id).nombre, d: await serie(id), color: PALETA[i % 8]}], id === 'sp_riesgo' ? {min: 0, max: 1} : {});
  }
  if (t.sp_roi_anual) {
    const a = t.sp_roi_anual.slice().reverse(); const g = echarts.init(document.getElementById('roi')); graficos.push(g);
    g.setOption({backgroundColor: 'transparent', grid: {left: 50, right: 20, top: 16, bottom: 60}, tooltip: {trigger: 'axis', backgroundColor: '#22262b', borderColor: C.borde, textStyle: {color: C.txt}, valueFormatter: v => fmt(v, 1) + ' %'},
      xAxis: {type: 'category', data: a.map(x => x.anyo), axisLine: {lineStyle: {color: C.borde}}}, yAxis: {type: 'value', splitLine: {lineStyle: {color: '#262a2f'}}, axisLabel: {formatter: '{value} %'}},
      dataZoom: [{type: 'inside', start: 60, end: 100}, {type: 'slider', height: 20, bottom: 10, start: 60, end: 100}],
      series: [{type: 'bar', data: a.map(x => ({value: x.roi, itemStyle: {color: x.roi >= 0 ? C.s3 : C.s8, borderRadius: x.roi >= 0 ? [4, 4, 0, 0] : [0, 0, 4, 4]}}))}]});
  }
};

rutas['metodologia'] = async () => {
  const p = await json('paneles.json');
  const err = Object.entries(CAT.errores || {});
  const ver = await json('verificacion.json').catch(() => null);
  app.innerHTML = `<div class="metodo"><h1>Metodología y fuentes</h1>
  <h2>Principios</h2><ul>
  <li><b>Solo datos públicos y gratuitos</b>, descargados cada día a las 06:00 (hora de Madrid) por GitHub Actions: FRED (Fed de St. Louis), Banco Central Europeo, Banco Mundial, FMI DataMapper, OCDE y los datos de Robert Shiller (Yale).</li>
  <li><b>Nada se rellena</b>: si una fuente falla, la serie aparece como "no disponible" y se mantiene el resto.</li>
  <li><b>Métricas propias</b>: diseño, nombre y fórmulas de este observatorio. No reproducen ni pretenden reproducir métricas de terceros (por ejemplo, de Into The Cryptoverse o de Benjamin Cowen).</li>
  <li><b>Historia que crece</b>: además de la historia completa de cada fuente, cada día se guarda una foto de las puntuaciones propias y de los datos nuevos detectados (<a href="data/puntuaciones.csv">puntuaciones.csv</a>).</li></ul>
  <h2>Percentil histórico sin mirar al futuro</h2>
  <p>Para cada indicador y cada mes t se calcula qué fracción de los valores observados hasta t (incluido) es menor que el valor de t. Así, la puntuación de, por ejemplo, 2007 usa solo datos conocidos hasta 2007. Los indicadores en los que "más bajo es peor" (curva de tipos, producción, confianza…) se invierten antes. Se exige un mínimo de 10 años de historia (5 en liquidez).</p>
  <h2>Riesgo de recesión</h2><p>Seis categorías (empleo, curva de tipos, crédito, actividad, inflación, sentimiento). Categoría = media de sus indicadores; total = media de categorías disponibles. Limitaciones: los datos se revisan después de publicarse (aquí se usa la versión actual, no la que se conocía en su momento, salvo la regla de Sahm en tiempo real); una puntuación alta no garantiza una recesión. La tabla de contraste del panel muestra cómo se comportó antes de cada recesión.</p>
  <h2>Riesgo de liquidez</h2><p>Liquidez neta de la Fed = activos totales (WALCL) − cuenta del Tesoro (WTREGEN) − repos inversos (RRPONTSYD); variación a 6 meses. Más: reservas bancarias, M2 EE. UU. y M2 EE. UU. + zona euro en dólares (interanual), NFCI, diferencial Baa, tipo real a 10 años y dólar amplio (interanual).</p>
  <h2>Otras métricas propias</h2><ul>
  <li><b>Regla de Sahm por estado</b>: media móvil de 3 meses del paro del estado menos su mínimo de los 12 meses anteriores; activada si ≥ 0,5 p.p.</li>
  <li><b>Riesgo S&P 500</b>: percentil histórico (sin mirar al futuro) del logaritmo del precio real entre su media de 10 años.</li>
  <li><b>Prima de riesgo simple</b>: rentabilidad por beneficios (E/P) menos el bono a 10 años.</li>
  <li><b>Índice del dólar</b>: se usa el índice amplio de la Reserva Federal (gratuito), no el DXY de ICE.</li></ul>
  <h2>Pendiente</h2><ul><li>Calendario de próximas publicaciones (clave gratuita de FRED).</li><li>Contribuciones por categoría al IPC, recortes de Challenger, M2 global completo (China, Japón), mapa de tipos oficiales, contribución de la IA al PIB e inversión en centros de datos: sin fuente gratuita fiable incorporada todavía.</li></ul>
  <h2>Estado de la última actualización</h2><p>${CAT.actualizado} · ${CAT.series.filter(s => s.ok).length} series correctas · ${err.length} incidencias.</p>
  ${err.length ? `<table><tbody>${err.map(([k, v]) => `<tr><td>${esc(k)}</td><td class="nota">${esc(v)}</td></tr>`).join('')}</tbody></table>` : ''}
  <h2>Control de calidad independiente</h2>
  <p>Cada día, un segundo programa que no comparte código con el de descarga vuelve a bajar una muestra de series de la fuente, recalcula a mano las cifras derivadas clave y las compara con lo publicado.</p>
  ${ver ? `<p><b>${ver.correctas}/${ver.total}</b> comprobaciones correctas · ${esc(ver.fecha)}</p><table><tbody>${ver.comprobaciones.map(c => `<tr><td>${c.ok ? '<span class="etiqueta bajo">✓ correcto</span>' : '<span class="etiqueta alto">✗ revisar</span>'}</td><td>${esc(c.comprobacion)}</td><td class="nota">${esc(c.detalle)}</td></tr>`).join('')}</tbody></table>` : '<p class="nota">Sin informe de verificación en esta actualización.</p>'}</div>`;
};

/* ---------- enrutador ---------- */
async function navegar() {
  limpiarGraficos();
  const [ruta, arg] = location.hash.replace(/^#\/?/, '').split('/');
  document.querySelectorAll('nav a').forEach(a => a.classList.toggle('activo', a.getAttribute('href') === '#/' + (ruta === 'grafico' ? 'graficos' : ruta)));
  document.body.classList.remove('menu-abierto');
  app.innerHTML = '<p class="cargando">Cargando…</p>';
  try { await (rutas[ruta] || rutas[''])(arg && decodeURIComponent(arg)); }
  catch (e) { console.error(e); app.innerHTML = `<div class="aviso">No se pudo cargar esta página: ${esc(e.message)}</div>`; }
  window.scrollTo(0, 0);
}
(async () => {
  try { CAT = await json('catalogo.json'); }
  catch (e) { app.innerHTML = '<div class="aviso">Todavía no hay datos publicados. La primera actualización automática los generará.</div>'; return; }
  document.getElementById('actualizado').textContent = 'Última actualización: ' + CAT.actualizado + ' (hora de Madrid)';
  window.addEventListener('hashchange', navegar); navegar();
})();
