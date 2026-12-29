# File: visualization_module.py
#
# [VERSIONE v3 - RESTYLING GRAFICO "TERMINALE OPZIONI"]
# Contiene TUTTE le funzioni di plotting. Rispetto alla v2 cambia SOLO la resa grafica:
# - stessi dati in ingresso, stesse serie tracciate, stessi nomi di funzione;
# - palette e superfici allineate ai token del sito kriterionquant.it;
# - livelli chiave (Spot, Flip, Wall, Max Pain) con cartellino nome+valore a bordo grafico;
# - inquadratura iniziale centrata sulla zona dove c'e' esposizione (i dati restano tutti
#   nel grafico: "Autoscale" nella barra del grafico mostra l'intero intervallo di strike);
# - export PNG ad alta risoluzione (vedi plotly_config).
# Nessun calcolo finanziario vive in questo modulo.
# -----------------------------------------------------------------------------

import plotly.graph_objects as go
import numpy as np
import pandas as pd
from scipy.interpolate import griddata

# -----------------------------------------------------------------------------
# 1. TEMA GRAFICO KRITERION QUANT
# -----------------------------------------------------------------------------
# Superfici, testo e accenti sono i token CSS del sito kriterionquant.it.
# Le coppie di colore delle serie (verde/rosso, viola/arancione) sono state scelte in modo
# che restino distinguibili anche con daltonismo rosso-verde e leggibili sul fondo scuro.
KRITERION_THEME = {
    'page_bgcolor':  '#090C12',   # sfondo pagina (uguale a .streamlit/config.toml)
    'paper_bgcolor': '#0F1622',   # pannello del grafico
    'plot_bgcolor':  '#0F1622',
    'font_color':    '#EAF0F8',
    'muted_color':   '#8B97AA',   # assi, sottotitoli, note
    'gridcolor':     'rgba(139,151,170,0.13)',
    'linecolor':     '#2C3A50',
    'zerolinecolor': '#3D4C63',
    'tag_ink':       '#090C12',   # testo dei cartellini su fondo colorato
    'color_bullish': '#22B988',   # call / esposizione positiva
    'color_bearish': '#D93A54',   # put / esposizione negativa
    'color_neutral': '#4F9DFF',   # spot
    'color_accent':  '#FFC24B',   # Gamma Flip, Vanna Flip, Max Pain
    # Colori esclusivi per VEX/DEX — non confondibili con il GEX
    'color_vex_pos': '#A97BF5',   # Viola (VEX positivo)
    'color_vex_neg': '#E8792B',   # Arancione (VEX negativo)
    'color_dex_pos': '#22B988',   # Verde (DEX positivo) — coerente con le caption utente
    'color_dex_neg': '#D93A54',   # Rosso  (DEX negativo) — coerente con le caption utente
    # NB: l'attribuzione "dealer long/short" della DEX e' un'IPOTESI di modello (delta grezzo
    # per OI, nessuna convenzione di segno dealer applicata), non una posizione osservata.
}

# Stesso carattere dell'interfaccia Streamlit ("Source Sans" e' incluso nell'app, nessun
# download esterno), con ripiego sui font di sistema.
FONT_FAMILY = ('"Source Sans", "Source Sans 3", "Source Sans Pro", -apple-system, '
               '"Segoe UI", Roboto, Helvetica, Arial, sans-serif')

# Scala sequenziale per la IV su tinte vicine (blu -> verde acqua -> chiaro), con luminosita'
# sempre crescente: scuro = volatilita' bassa, chiaro = alta.
IV_COLORSCALE = [
    [0.00, '#2B4C9B'], [0.25, '#1E7FB0'], [0.50, '#1CB3A4'],
    [0.75, '#7FE0AE'], [1.00, '#F2F8B8'],
]

BRAND_TAG = 'KRITERION QUANT'

# Margini dei grafici "a scala di strike": a destra resta una fascia per i cartellini.
_LADDER_MARGIN = dict(l=58, r=90, t=72, b=52)
_TAG_HEIGHT_PX = 31     # altezza di un cartellino a due righe
_MAX_BAR_PX = 22        # spessore massimo di una barra


def plotly_config(filename='kriterion_chart'):
    """
    Configurazione da passare a st.plotly_chart(..., config=...).

    Il pulsante fotocamera scarica un PNG a risoluzione tripla (scale=3), adatto ad
    articoli, video e social; la barra strumenti resta essenziale (zoom, pan, autoscale).
    """
    return {
        'displaylogo': False,
        'modeBarButtonsToRemove': ['lasso2d', 'select2d'],
        'toImageButtonOptions': {'format': 'png', 'filename': filename, 'scale': 3},
    }


# -----------------------------------------------------------------------------
# 2. HELPER DI FORMATTAZIONE E LAYOUT (solo presentazione)
# -----------------------------------------------------------------------------
def _fmt_compact(value, money=False, signed=True):
    """Numero in forma compatta per i tooltip: 1.23 B / 527.6 M / 12.4 k."""
    if value is None or not np.isfinite(value):
        return 'n/d'
    a = abs(value)
    if a >= 1e9:
        txt = f"{a / 1e9:.2f} B"
    elif a >= 1e6:
        txt = f"{a / 1e6:.1f} M"
    elif a >= 1e4:
        txt = f"{a / 1e3:.1f} k"
    else:
        txt = f"{a:,.0f}"
    sign = ('+' if value > 0 else '−' if value < 0 else '') if signed else ('−' if value < 0 else '')
    return f"{sign}{'$' if money else ''}{txt}"


def _fmt_level(value, decimals=2):
    """Valore di un livello di prezzo: 7,397.12 (o 7,400 con decimals=0)."""
    return f"{value:,.{decimals}f}"


def _swatch(color, label):
    """Quadratino colorato + etichetta, per spiegare i colori nel sottotitolo."""
    return f"<span style='color:{color}'>■</span> {label}"


def _apply_base_layout(fig, title, subtitle, height, margin, showlegend=False, compact=False):
    """Layout comune: superfici, carattere, titolo a sinistra con sottotitolo, tooltip."""
    title_px = 15 if compact else 17
    title_html = f"<b>{title}</b>"
    if subtitle:
        title_html += (f"<br><span style='font-size:12px;color:{KRITERION_THEME['muted_color']}'>"
                       f"{subtitle}</span>")
    fig.update_layout(
        height=height,
        margin=margin,
        paper_bgcolor=KRITERION_THEME['paper_bgcolor'],
        plot_bgcolor=KRITERION_THEME['plot_bgcolor'],
        font=dict(color=KRITERION_THEME['font_color'], family=FONT_FAMILY, size=12.5),
        title=dict(
            text=title_html, x=0, xanchor='left', xref='container',
            y=1 - 16.0 / height, yanchor='top', yref='container', pad=dict(l=16),
            font=dict(size=title_px, color=KRITERION_THEME['font_color'], family=FONT_FAMILY),
        ),
        showlegend=showlegend,
        legend=dict(
            orientation='h', x=0, xanchor='left', y=1.0, yanchor='bottom',
            bgcolor='rgba(0,0,0,0)', font=dict(size=12, color=KRITERION_THEME['muted_color']),
            traceorder='normal',
        ),
        hoverlabel=dict(
            bgcolor='#161E2A', bordercolor=KRITERION_THEME['linecolor'],
            font=dict(size=12.5, family=FONT_FAMILY, color=KRITERION_THEME['font_color']),
            namelength=-1,
        ),
        modebar=dict(bgcolor='rgba(0,0,0,0)', color='#5E6A7C',
                     activecolor=KRITERION_THEME['font_color']),
        dragmode='zoom',
    )
    return fig


def _add_footer(fig, margin, note=None):
    """Riga a pie' di grafico: nota metodologica a sinistra, firma a destra."""
    y_shift = -(margin['b'] - 13)
    if note:
        fig.add_annotation(
            text=note, xref='paper', yref='paper', x=0, y=0, xanchor='left', yanchor='middle',
            xshift=-(margin['l'] - 16), yshift=y_shift, showarrow=False,
            font=dict(size=11, color=KRITERION_THEME['muted_color']),
        )
    fig.add_annotation(
        text=BRAND_TAG, xref='paper', yref='paper', x=1, y=0, xanchor='right', yanchor='middle',
        xshift=margin['r'] - 14, yshift=y_shift, showarrow=False, opacity=0.75,
        font=dict(size=10, color='#5E6A7C'),
    )
    return fig


def _focus_range(strikes, weights, anchors=(), tail=0.01, pad_frac=0.07, min_span_frac=0.04):
    """
    Inquadratura iniziale dell'asse strike (SOLO vista: nessun dato viene scartato).

    Tiene la fascia di strike che contiene la quasi totalita' della grandezza tracciata
    (code tagliate a `tail` per lato, pesate sul valore assoluto) e la allarga fino a
    comprendere i livelli da mostrare (spot, flip, wall). Con pochi strike o pesi nulli
    restituisce l'intero intervallo.
    """
    s = np.asarray(strikes, dtype=float)
    w = np.abs(np.asarray(weights, dtype=float))
    ok = np.isfinite(s) & np.isfinite(w)
    s, w = s[ok], w[ok]
    anchors = [float(a) for a in anchors if a is not None and np.isfinite(a)]
    if s.size == 0:
        if anchors:
            return min(anchors) * 0.97, max(anchors) * 1.03
        return 0.0, 1.0

    data_lo, data_hi = float(s.min()), float(s.max())
    lo, hi = data_lo, data_hi
    if w.sum() > 0 and s.size > 8:
        order = np.argsort(s)
        s_sorted = s[order]
        cum = np.cumsum(w[order]) / w.sum()
        lo = float(s_sorted[min(np.searchsorted(cum, tail), s.size - 1)])
        hi = float(s_sorted[min(np.searchsorted(cum, 1.0 - tail), s.size - 1)])

    for a in anchors:
        lo, hi = min(lo, a), max(hi, a)

    center_ref = anchors[0] if anchors else (lo + hi) / 2.0
    min_span = abs(center_ref) * min_span_frac
    if (hi - lo) < min_span:
        mid = (lo + hi) / 2.0
        lo, hi = mid - min_span / 2.0, mid + min_span / 2.0

    pad = (hi - lo) * pad_frac
    lo, hi = lo - pad, hi + pad
    # Non uscire dai dati disponibili (oltre un piccolo bordo), salvo per includere un livello.
    edge = (data_hi - data_lo) * 0.02 if data_hi > data_lo else abs(data_lo) * 0.01
    lo = max(lo, min([data_lo - edge] + [a - pad for a in anchors]))
    hi = min(hi, max([data_hi + edge] + [a + pad for a in anchors]))
    return lo, hi


def _bar_width(strikes, lo, hi, plot_px):
    """Spessore delle barre in unita' di strike: riempie il passo tra strike, max ~22 px."""
    s = np.unique(np.asarray(strikes, dtype=float))
    s = s[np.isfinite(s) & (s >= lo) & (s <= hi)]
    if s.size < 2 or hi <= lo:
        return None
    step = float(np.min(np.diff(s)))
    units_per_px = (hi - lo) / max(plot_px, 1)
    return max(min(step * 0.80, _MAX_BAR_PX * units_per_px), units_per_px * 1.0)


def _style_ladder_axes(fig, lo, hi):
    """Assi dei grafici a barre orizzontali: strike su Y (crescente verso il basso)."""
    grid = KRITERION_THEME['gridcolor']
    muted = KRITERION_THEME['muted_color']
    fig.update_xaxes(
        showgrid=True, gridcolor=grid, gridwidth=1, zeroline=True,
        zerolinecolor=KRITERION_THEME['zerolinecolor'], zerolinewidth=1,
        showline=False, ticks='', tickfont=dict(size=11.5, color=muted),
        title=None, fixedrange=False,
    )
    fig.update_yaxes(
        # Intervallo [alto, basso]: mantiene l'orientamento della v2 (strike bassi in alto).
        range=[hi, lo], autorange=False,
        showgrid=True, gridcolor=grid, gridwidth=1, zeroline=False,
        showline=False, ticks='', tickfont=dict(size=11.5, color=muted),
        tickformat=',.2~f', hoverformat=',.2~f', title=None,
        showspikes=True, spikemode='across', spikesnap='cursor', spikethickness=1,
        spikecolor=KRITERION_THEME['linecolor'], spikedash='solid',
    )
    fig.update_layout(hovermode='y unified', bargap=0)
    try:
        # Estremita' arrotondate delle barre (Plotly >= 5.19); ignorato sulle versioni precedenti.
        fig.update_layout(barcornerradius=2)
    except Exception:
        pass
    return fig


def _add_levels(fig, levels, lo, hi, plot_px):
    """
    Disegna i livelli di prezzo (linea orizzontale + cartellino nome/valore nella fascia destra).

    levels: lista di dict(value, name, color, dash, decimals, ink).
    I cartellini vicini vengono distanziati in verticale per non sovrapporsi; la linea
    resta esattamente sul valore.
    """
    levels = [lv for lv in levels if lv.get('value') is not None and np.isfinite(lv['value'])]
    if not levels or hi <= lo:
        return fig

    px_per_unit = plot_px / (hi - lo)
    wanted = np.array([(lv['value'] - lo) * px_per_unit for lv in levels], dtype=float)
    order = np.argsort(wanted)
    pos = wanted[order].copy()
    gap = _TAG_HEIGHT_PX + 3
    for _ in range(60):                      # rilassamento: allontana i cartellini sovrapposti
        moved = False
        for i in range(len(pos) - 1):
            if pos[i + 1] - pos[i] < gap - 0.01:
                shift = (gap - (pos[i + 1] - pos[i])) / 2.0
                pos[i] -= shift
                pos[i + 1] += shift
                moved = True
        if not moved:
            break
    placed = np.empty_like(pos)
    placed[order] = pos

    for lv, y_px, y_wanted in zip(levels, placed, wanted):
        fig.add_shape(
            type='line', xref='paper', x0=0, x1=1, yref='y', y0=lv['value'], y1=lv['value'],
            line=dict(color=lv['color'], width=lv.get('width', 1.6), dash=lv.get('dash', 'solid')),
            layer='above',
        )
        fig.add_annotation(
            xref='paper', x=1, xanchor='left', xshift=6,
            yref='y', y=lv['value'], yanchor='middle', yshift=-(y_px - y_wanted),
            text=(f"<span style='font-size:9.5px'>{lv['name'].upper()}</span><br>"
                  f"<b>{_fmt_level(lv['value'], lv.get('decimals', 2))}</b>"),
            align='left', showarrow=False,
            font=dict(size=12, color=lv.get('ink', KRITERION_THEME['tag_ink']), family=FONT_FAMILY),
            bgcolor=lv['color'], bordercolor=lv['color'], borderwidth=1, borderpad=3,
        )
    return fig


def _label_top_bars(fig, strikes, values, lo, hi, plot_px, n=4, skip=()):
    """
    Scrive lo strike accanto alle barre piu' lunghe nella vista (poche, per non affollare):
    cosi' i nodi principali si leggono anche in un'immagine statica, senza passare il mouse.
    """
    s = np.asarray(strikes, dtype=float)
    v = np.asarray(values, dtype=float)
    ok = np.isfinite(s) & np.isfinite(v) & (s >= lo) & (s <= hi) & (v != 0)
    s, v = s[ok], v[ok]
    if s.size == 0 or hi <= lo:
        return fig
    px_per_unit = plot_px / (hi - lo)
    taken = [float(k) for k in skip if k is not None]
    labelled = 0
    for i in np.argsort(-np.abs(v)):
        if labelled >= n:
            break
        if any(abs(s[i] - t) * px_per_unit < 16 for t in taken):
            continue
        right = v[i] > 0
        fig.add_annotation(
            x=v[i], y=s[i], xref='x', yref='y', text=f"{s[i]:,.6g}", showarrow=False,
            xanchor='left' if right else 'right', xshift=4 if right else -4, yanchor='middle',
            font=dict(size=11, color='#C9D3E0', family=FONT_FAMILY),
            bgcolor='rgba(15,22,34,0.80)', borderpad=1,
        )
        taken.append(float(s[i]))
        labelled += 1
    return fig


def _pad_x_range(fig, values_list, strikes, lo, hi, pad=0.12):
    """Intervallo X sui valori in vista, con un margine laterale per le etichette."""
    s = np.asarray(strikes, dtype=float)
    in_view = (s >= lo) & (s <= hi)
    vals = np.concatenate([np.asarray(v, dtype=float)[in_view] for v in values_list] + [[0.0]])
    vals = vals[np.isfinite(vals)]
    x_min, x_max = float(vals.min()), float(vals.max())
    span = x_max - x_min
    if span > 0:
        fig.update_xaxes(range=[x_min - span * pad, x_max + span * pad])
    return fig


def _spot_level(spot_price):
    return dict(value=spot_price, name='Spot', color=KRITERION_THEME['color_neutral'],
                dash='solid', decimals=2)


def _flip_level(value, name):
    return dict(value=value, name=name, color=KRITERION_THEME['color_accent'],
                dash='dash', decimals=2)


def _signed_profile_chart(df_plot, value_col, value_label, pos_color, neg_color,
                          levels, title, subtitle, note, height, compact):
    """Grafico a barre orizzontali colorate per segno (GEX, DEX, VEX): una barra per strike."""
    margin = dict(_LADDER_MARGIN)
    plot_px = height - margin['t'] - margin['b']
    anchors = [lv['value'] for lv in levels if lv.get('value') is not None]
    lo, hi = _focus_range(df_plot['Strike'], df_plot[value_col], anchors=anchors)

    values = df_plot[value_col].to_numpy(dtype=float)
    colors = np.where(values > 0, pos_color, neg_color)
    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=values, y=df_plot['Strike'], orientation='h',
        marker=dict(color=colors, line=dict(width=0)),
        width=_bar_width(df_plot['Strike'], lo, hi, plot_px),
        name=value_label,
        customdata=[_fmt_compact(v, money=True) for v in values],
        hovertemplate=f"{value_label}: <b>%{{customdata}}</b><extra></extra>",
    ))
    _apply_base_layout(fig, title, subtitle, height, margin, showlegend=False, compact=compact)
    _style_ladder_axes(fig, lo, hi)
    if not compact:
        _pad_x_range(fig, [values], df_plot['Strike'], lo, hi)
        _label_top_bars(fig, df_plot['Strike'], values, lo, hi, plot_px, n=4)
    _add_levels(fig, levels, lo, hi, plot_px)
    _add_footer(fig, margin, note=None if compact else note)
    return fig


def _two_sided_chart(df_plot, strike_col, right_col, left_col_neg, left_col_abs, right_name,
                     left_name, right_hover, left_hover, weights, levels, title, subtitle, note,
                     height, compact, value_fmt=',.0f', right_custom=None, right_extra_hover='',
                     label_bars=True):
    """Grafico bidirezionale (call a destra, put a sinistra): OI, volumi, rapporto Vol/OI."""
    margin = dict(_LADDER_MARGIN)
    # Spazio per la legenda sopra al grafico (nei riquadri stretti i nomi lunghi vanno su due righe).
    margin['t'] = 108 if (compact and len(right_name) + len(left_name) > 28) else 88
    plot_px = height - margin['t'] - margin['b']
    anchors = [lv['value'] for lv in levels if lv.get('value') is not None]
    lo, hi = _focus_range(df_plot[strike_col], weights, anchors=anchors)
    width = _bar_width(df_plot[strike_col], lo, hi, plot_px)

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=df_plot[right_col], y=df_plot[strike_col], orientation='h', name=right_name,
        marker=dict(color=KRITERION_THEME['color_bullish'], line=dict(width=0)), width=width,
        customdata=right_custom,
        hovertemplate=f"{right_hover}: <b>%{{x:{value_fmt}}}</b>{right_extra_hover}<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        x=df_plot[left_col_neg], y=df_plot[strike_col], orientation='h', name=left_name,
        marker=dict(color=KRITERION_THEME['color_bearish'], line=dict(width=0)), width=width,
        customdata=df_plot[left_col_abs],
        hovertemplate=f"{left_hover}: <b>%{{customdata:{value_fmt}}}</b><extra></extra>",
    ))
    _apply_base_layout(fig, title, subtitle, height, margin, showlegend=True, compact=compact)
    _style_ladder_axes(fig, lo, hi)
    fig.update_layout(barmode='relative')
    if not compact and label_bars:
        _pad_x_range(fig, [df_plot[right_col], df_plot[left_col_neg]], df_plot[strike_col], lo, hi)
        tagged = [lv['value'] for lv in levels if lv.get('name') != 'Spot']
        for col in (right_col, left_col_neg):
            _label_top_bars(fig, df_plot[strike_col], df_plot[col], lo, hi, plot_px, n=3, skip=tagged)
    _add_levels(fig, levels, lo, hi, plot_px)
    _add_footer(fig, margin, note=None if compact else note)
    return fig


# -----------------------------------------------------------------------------
# 3. GEX PROFILE (Orizzontale)
# -----------------------------------------------------------------------------
def create_gex_profile_chart(df_gex_profile, spot_price, gamma_switch_point, expiry_label,
                             height=760, compact=False):
    """Crea il Bar Chart GEX (orizzontale, strike su Asse Y)."""
    range_lower = spot_price * 0.80
    range_upper = spot_price * 1.20
    df_plot = df_gex_profile[
        (df_gex_profile['Strike'] >= range_lower) &
        (df_gex_profile['Strike'] <= range_upper)
    ].copy()

    levels = [_spot_level(spot_price)]
    if gamma_switch_point is not None:
        levels.append(_flip_level(gamma_switch_point, 'Gamma Flip'))

    legend = (f"{_swatch(KRITERION_THEME['color_bullish'], 'gamma positivo')} &nbsp; "
              f"{_swatch(KRITERION_THEME['color_bearish'], 'gamma negativo')}")
    subtitle = (f"Scadenza {expiry_label}" if compact
                else f"Scadenza {expiry_label} · Net GEX per strike, $ nozionali · {legend}")
    return _signed_profile_chart(
        df_plot, 'Net_GEX', 'Net GEX',
        KRITERION_THEME['color_bullish'], KRITERION_THEME['color_bearish'], levels,
        title="Profilo GEX", subtitle=subtitle,
        note="Dati entro ±20% dallo spot · il Net totale include tutti gli strike",
        height=height, compact=compact,
    )


# -----------------------------------------------------------------------------
# 4. OI DISTRIBUTION (Orizzontale)
# -----------------------------------------------------------------------------
def create_oi_profile_chart(df_oi_profile, spot_price, expiry_label,
                            put_wall_strike=None, call_wall_strike=None,
                            height=760, compact=False):
    """
    Crea il Grafico OI Bidirezionale (orizzontale, strike su Asse Y).

    put_wall_strike / call_wall_strike (facoltativi): se passati, i due strike gia'
    calcolati dall'app vengono evidenziati con linea e cartellino.
    """
    levels = [_spot_level(spot_price)]
    if put_wall_strike:
        levels.append(dict(value=float(put_wall_strike), name='Put Wall', dash='dot', decimals=0,
                           color=KRITERION_THEME['color_bearish'], ink='#FFFFFF'))
    if call_wall_strike:
        levels.append(dict(value=float(call_wall_strike), name='Call Wall', dash='dot', decimals=0,
                           color=KRITERION_THEME['color_bullish']))

    weights = df_oi_profile['Calls_OI'] + df_oi_profile['Puts_OI']
    return _two_sided_chart(
        df_oi_profile, 'Strike', 'Calls_OI', 'Puts_OI_Neg', 'Puts_OI',
        "Calls OI (Resistenza)", "Puts OI (Supporto)", "Calls OI", "Puts OI",
        weights, levels,
        title="Distribuzione OI",
        subtitle=(f"Scadenza {expiry_label}" if compact
                  else f"Scadenza {expiry_label} · contratti aperti per strike (put a sinistra, call a destra)"),
        note="Dati entro ±25% dallo spot · Wall cercati entro ±10%",
        height=height, compact=compact,
    )


# -----------------------------------------------------------------------------
# 5. VOLUME DISTRIBUTION (Orizzontale)
# -----------------------------------------------------------------------------
def create_volume_profile_chart(df_vol_profile, spot_price, expiry_label,
                                height=680, compact=False):
    """Crea il Grafico Volumi Bidirezionale (orizzontale, strike su Asse Y)."""
    weights = df_vol_profile['Calls_Vol'] + df_vol_profile['Puts_Vol']
    return _two_sided_chart(
        df_vol_profile, 'Strike', 'Calls_Vol', 'Puts_Vol_Neg', 'Puts_Vol',
        "Calls Volume", "Puts Volume", "Calls Vol", "Puts Vol",
        weights, [_spot_level(spot_price)],
        title="Distribuzione Volumi",
        subtitle=(f"Scadenza {expiry_label}" if compact
                  else f"Scadenza {expiry_label} · contratti scambiati oggi per strike (put a sinistra, call a destra)"),
        note="Dati entro ±25% dallo spot",
        height=height, compact=compact,
    )


# -----------------------------------------------------------------------------
# 6. MAX PAIN (curva del payout)
# -----------------------------------------------------------------------------
def create_max_pain_chart(df_payouts, max_pain_strike, expiry_label, height=520):
    """
    Crea il grafico del Payout Totale (Max Pain).

    Il payout totale e' una funzione dello strike di chiusura: viene tracciato come curva
    (strike in ascissa) e il suo minimo, lo strike di Max Pain, e' marcato con linea e
    cartellino. La vista iniziale e' centrata attorno al minimo; "Autoscale" mostra
    l'intera catena.
    """
    margin = dict(l=64, r=30, t=96, b=58)
    fig = go.Figure()
    _apply_base_layout(
        fig, "Payout Totale a Scadenza (Max Pain)",
        f"Scadenza {expiry_label} · payout complessivo delle opzioni per ogni strike di chiusura; "
        f"il minimo della curva è il Max Pain",
        height, margin,
    )
    if df_payouts is None or df_payouts.empty or max_pain_strike is None:
        fig.add_annotation(text="Dati insufficienti per il grafico Max Pain.", xref='paper',
                           yref='paper', x=0.5, y=0.5, showarrow=False,
                           font=dict(size=15, color=KRITERION_THEME['muted_color']))
        return fig

    df = df_payouts.sort_values('Strike')
    strikes = df['Strike'].to_numpy(dtype=float)
    payout = df['Total_Payout'].to_numpy(dtype=float)
    color = KRITERION_THEME['color_neutral']

    fig.add_trace(go.Scatter(
        x=strikes, y=payout, mode='lines', name="Total Payout ($)",
        line=dict(color=color, width=2, shape='linear'),
        fill='tozeroy', fillcolor='rgba(79,157,255,0.12)',
        customdata=[_fmt_compact(v, money=True, signed=False) for v in payout],
        hovertemplate="Payout totale: <b>%{customdata}</b><extra></extra>",
    ))

    # Vista iniziale: la conca attorno al minimo (payout entro ~10 volte il minimo, almeno ±6%).
    min_payout = float(np.nanmin(payout))
    near = strikes[payout <= max(min_payout * 10.0, min_payout + 1.0)]
    lo = min(float(near.min()), max_pain_strike * 0.94)
    hi = max(float(near.max()), max_pain_strike * 1.06)
    pad = (hi - lo) * 0.04
    lo, hi = max(lo - pad, float(strikes.min())), min(hi + pad, float(strikes.max()))
    in_view = payout[(strikes >= lo) & (strikes <= hi)]
    y_top = float(np.nanmax(in_view)) * 1.10 if in_view.size else float(np.nanmax(payout))

    grid = KRITERION_THEME['gridcolor']
    muted = KRITERION_THEME['muted_color']
    fig.update_xaxes(range=[lo, hi], showgrid=False, zeroline=False, showline=True,
                     linecolor=KRITERION_THEME['linecolor'], ticks='',
                     tickfont=dict(size=11.5, color=muted), tickformat=',.2~f',
                     hoverformat=',.2~f',
                     title=dict(text="Strike di chiusura", font=dict(size=12, color=muted)),
                     showspikes=True, spikemode='across', spikesnap='cursor', spikethickness=1,
                     spikecolor=KRITERION_THEME['linecolor'], spikedash='solid')
    fig.update_yaxes(range=[0, y_top], showgrid=True, gridcolor=grid, zeroline=False,
                     showline=False, ticks='', tickfont=dict(size=11.5, color=muted),
                     title=dict(text="Payout totale ($)", font=dict(size=12, color=muted)))
    fig.update_layout(hovermode='x unified')

    accent = KRITERION_THEME['color_accent']
    fig.add_shape(type='line', xref='x', x0=max_pain_strike, x1=max_pain_strike,
                  yref='paper', y0=0, y1=1, line=dict(color=accent, width=1.6, dash='dash'))
    fig.add_trace(go.Scatter(
        x=[max_pain_strike], y=[min_payout], mode='markers', hoverinfo='skip', showlegend=False,
        marker=dict(size=10, color=accent, line=dict(color=KRITERION_THEME['paper_bgcolor'], width=2)),
    ))
    fig.add_annotation(
        xref='x', x=max_pain_strike, yref='paper', y=1, yanchor='bottom', yshift=4,
        text=f"<span style='font-size:9.5px'>MAX PAIN</span><br><b>{max_pain_strike:,.0f}</b>",
        showarrow=False, align='center',
        font=dict(size=12, color=KRITERION_THEME['tag_ink'], family=FONT_FAMILY),
        bgcolor=accent, bordercolor=accent, borderwidth=1, borderpad=3,
    )
    _add_footer(fig, margin)
    return fig


# -----------------------------------------------------------------------------
# 7. VOLATILITY SURFACE 3D
# -----------------------------------------------------------------------------
def create_volatility_surface_3d(df_all_processed, min_delta=0.05):
    """
    Crea la superficie 3D della Volatilità Implicita (IV).

    min_delta: soglia sul |Delta|. Tiene solo le opzioni con |Delta| >= min_delta,
    escludendo le ali profondamente OTM (delta ~0) che sono illiquide, di fatto
    intradabili e con IV quotata inaffidabile (picchi artificiali fino al 200-300%).
    Il delta e' una misura di "quanto OTM" migliore della sola distanza in strike,
    perche' tiene conto di tempo alla scadenza e volatilita'.
    """
    height = 780
    margin = dict(l=0, r=0, t=72, b=30)
    muted = KRITERION_THEME['muted_color']
    try:
        df_surf_puts  = df_all_processed[(df_all_processed['Type'] == 'Put') &
                                         (df_all_processed['Moneyness'] < 1.0) &
                                         (df_all_processed['Delta'].abs() >= min_delta)].copy()
        df_surf_calls = df_all_processed[(df_all_processed['Type'] == 'Call') &
                                         (df_all_processed['Moneyness'] > 1.0) &
                                         (df_all_processed['Delta'].abs() >= min_delta)].copy()
        df_surf = pd.concat([df_surf_puts, df_surf_calls])
        # IV = volatilita' implicita annualizzata, frazione decimale (0.14 = 14%).
        # Cap di sicurezza a 2.0 (200%) contro eventuali outlier residui.
        df_surf = df_surf[(df_surf['IV'] > 0.01) & (df_surf['IV'] < 2.00)]
        df_surf = df_surf.dropna(subset=['IV', 'DTE_Days', 'Strike', 'Delta'])
        if len(df_surf) < 20:
            raise Exception("Dati OTM insufficienti.")

        # Griglia di interpolazione piu' fitta della v2 (90x90 invece di 50x50): stessa
        # interpolazione lineare sugli stessi punti, solo campionata con maggiore dettaglio.
        x_grid = np.linspace(df_surf['DTE_Days'].min(), df_surf['DTE_Days'].max(), 90)
        y_grid = np.linspace(df_surf['Strike'].min(), df_surf['Strike'].max(), 90)
        X_grid, Y_grid = np.meshgrid(x_grid, y_grid)
        pts    = (df_surf['DTE_Days'], df_surf['Strike'])
        Z_lin  = griddata(pts, df_surf['IV'], (X_grid, Y_grid), method='linear')
        # Riempi i buchi (NaN fuori dall'inviluppo convesso) con 'nearest': niente fori fuorvianti.
        Z_near = griddata(pts, df_surf['IV'], (X_grid, Y_grid), method='nearest')
        Z_grid = np.where(np.isnan(Z_lin), Z_near, Z_lin)
        # IV in PERCENTUALE per leggibilita' (0.14 -> 14%): l'asse mostra 20, 40, 60... non 0.2, 0.4.
        Z_grid_pct = Z_grid * 100.0

        fig = go.Figure()
        fig.add_trace(go.Surface(
            x=X_grid, y=Y_grid, z=Z_grid_pct,
            colorscale=IV_COLORSCALE,
            colorbar=dict(
                title=dict(text='IV (%)', side='top', font=dict(size=12, color=muted)),
                thickness=12, len=0.60, x=0.97, y=0.52, outlinewidth=0,
                tickfont=dict(size=11.5, color=muted), ticks='',
            ),
            contours=dict(z=dict(show=True, usecolormap=False, color='rgba(9,12,18,0.35)', width=1)),
            lighting=dict(ambient=0.78, diffuse=0.55, specular=0.10, roughness=0.80, fresnel=0.05),
            lightposition=dict(x=-200, y=-300, z=600),
            name="IV Surface",
            hovertemplate="<b>DTE: %{x:.0f} gg</b><br>Strike: %{y:,.0f}<br>IV: %{z:.1f}%<extra></extra>"
        ))
        _apply_base_layout(
            fig, "Superficie di Volatilità Implicita (IV)",
            f"Opzioni OTM, tutte le scadenze · |Δ| ≥ {min_delta:.2f} · superficie interpolata",
            height, margin,
        )
        axis_style = dict(
            gridcolor='rgba(139,151,170,0.22)', zerolinecolor='rgba(139,151,170,0.22)',
            showbackground=True, backgroundcolor='#0C121C',
            tickfont=dict(size=11, color=muted), title_font=dict(size=12, color=muted),
        )
        fig.update_layout(
            scene=dict(
                xaxis=dict(title_text='Days to Expiry (DTE)', **axis_style),
                yaxis=dict(title_text='Strike Price', tickformat=',.0f', **axis_style),
                zaxis=dict(title_text='Implied Volatility (%)', **axis_style),
                bgcolor=KRITERION_THEME['paper_bgcolor'],
                aspectmode='manual', aspectratio=dict(x=1.30, y=1.50, z=0.85),
                camera=dict(eye=dict(x=1.50, y=-1.62, z=0.78), center=dict(x=0, y=0, z=-0.24)),
            ),
        )
        _add_footer(fig, dict(l=0, r=-2, t=0, b=10))
        return fig
    except Exception as e:
        print(f"[ERRORE in create_volatility_surface_3d]: {e}")
        fig = go.Figure()
        _apply_base_layout(fig, "Superficie di Volatilità Implicita (IV)", None, height, margin)
        fig.add_annotation(
            text="Dati OTM insufficienti per costruire la superficie di volatilità.",
            xref="paper", yref="paper", x=0.5, y=0.5, showarrow=False,
            font=dict(size=16, color=KRITERION_THEME['font_color'])
        )
        fig.update_xaxes(visible=False)
        fig.update_yaxes(visible=False)
        return fig


# -----------------------------------------------------------------------------
# 8. ACTIVITY RATIO / DRIFT DETAIL (Orizzontale)
# -----------------------------------------------------------------------------
def create_activity_ratio_chart(df_activity_profile, spot_price, expiry_label, height=680):
    """Crea il Grafico del Rapporto Vol/OI (Drift) (orizzontale)."""
    df = df_activity_profile
    # L'inquadratura segue i volumi: e' li' che il rapporto Vol/OI e' significativo.
    weights = df['Call_Vol'] + df['Put_Vol']
    return _two_sided_chart(
        df, 'Strike', 'Call_Activity_Ratio', 'Put_Activity_Ratio_Neg', 'Put_Activity_Ratio',
        "Call Activity (Vol/OI)", "Put Activity (Vol/OI)", "Call Vol/OI", "Put Vol/OI",
        weights, [_spot_level(spot_price)],
        title="Rapporto Vol/OI per strike (Drift)",
        subtitle=f"Scadenza {expiry_label} · volume di oggi ÷ (OI + 1); sopra 1 il volume supera l'OI esistente",
        note="Dati entro ±25% dallo spot",
        height=height, compact=False, value_fmt='.2f',
        right_custom=df['Call_Vol'],
        right_extra_hover=" · volume %{customdata:,.0f}",
        label_bars=False,
    )


# -----------------------------------------------------------------------------
# 9. DRIFT ARROW (Sintesi)
# -----------------------------------------------------------------------------
def create_drift_arrow_chart(drift_score, spot_price, expiry_label):
    """Crea un grafico a freccia che sintetizza la direzione del drift dei volumi."""
    fig = go.Figure()

    if drift_score > spot_price:
        color = KRITERION_THEME['color_bullish']
        text  = "Drift Rialzista"
    elif drift_score < spot_price:
        color = KRITERION_THEME['color_bearish']
        text  = "Drift Ribassista"
    else:
        color = KRITERION_THEME['color_neutral']
        text  = "Drift Neutrale"

    min_val = min(spot_price, drift_score)
    max_val = max(spot_price, drift_score)
    padding = (max_val - min_val) * 1.5
    if padding == 0:
        padding = spot_price * 0.01
    x_range = [min_val - padding, max_val + padding]

    margin = dict(l=24, r=24, t=72, b=46)
    _apply_base_layout(
        fig, "Sintesi Drift Volumi (VWAS) vs Spot",
        f"Scadenza {expiry_label} · baricentro dei volumi di oggi (call + put) rispetto allo spot",
        210, margin,
    )
    # Binario di riferimento + freccia dallo spot al VWAS.
    fig.add_shape(type='line', xref='paper', x0=0, x1=1, yref='y', y0=0, y1=0,
                  line=dict(color=KRITERION_THEME['linecolor'], width=1))
    if drift_score != spot_price:
        fig.add_annotation(
            x=drift_score, y=0, ax=spot_price, ay=0, xref='x', yref='y', axref='x', ayref='y',
            text='', showarrow=True, arrowhead=2, arrowsize=1.1, arrowwidth=3.5, arrowcolor=color,
        )
    fig.add_trace(go.Scatter(
        x=[spot_price, drift_score], y=[0, 0], mode='markers',
        marker=dict(size=[13, 13], color=[KRITERION_THEME['color_neutral'], color],
                    opacity=[1, 0 if drift_score != spot_price else 1],
                    line=dict(color=KRITERION_THEME['paper_bgcolor'], width=2)),
        customdata=["Spot", "Drift Score (VWAS)"],
        hovertemplate="%{customdata}: <b>%{x:,.2f}</b><extra></extra>",
        name="Drift Direzionale",
    ))
    drift_ink = '#FFFFFF' if color == KRITERION_THEME['color_bearish'] else KRITERION_THEME['tag_ink']
    drift_right = drift_score >= spot_price
    for x, label, bg, ink, anchor in [
        (spot_price, f"<span style='font-size:9.5px'>SPOT</span><br><b>{spot_price:,.2f}</b>",
         KRITERION_THEME['color_neutral'], KRITERION_THEME['tag_ink'],
         'right' if drift_right else 'left'),
        (drift_score, f"<span style='font-size:9.5px'>{text.upper()}</span><br><b>{drift_score:,.2f}</b>",
         color, drift_ink, 'left' if drift_right else 'right'),
    ]:
        fig.add_annotation(
            x=x, y=0, xref='x', yref='y', yshift=30, xanchor=anchor, yanchor='middle',
            xshift=-4 if anchor == 'right' else 4,
            text=label, showarrow=False, align='left',
            font=dict(size=12, color=ink, family=FONT_FAMILY),
            bgcolor=bg, bordercolor=bg, borderwidth=1, borderpad=3,
        )
    muted = KRITERION_THEME['muted_color']
    fig.update_xaxes(range=x_range, showgrid=True, gridcolor=KRITERION_THEME['gridcolor'],
                     zeroline=False, showline=False, ticks='', tickformat=',.2~f',
                     tickfont=dict(size=11.5, color=muted), title=None)
    fig.update_yaxes(visible=False, range=[-1, 1.6], fixedrange=True)
    fig.update_layout(hovermode='closest')
    _add_footer(fig, margin)
    return fig


# -----------------------------------------------------------------------------
# 10. DEX PROFILE (Orizzontale)
# -----------------------------------------------------------------------------
def create_dex_profile_chart(df_dex_profile, spot_price, expiry_label, height=720):
    """
    Crea il Bar Chart della Delta Exposure (DEX) per Strike.

    Stile: Bar chart orizzontale (strike su asse Y), identico al GEX.
    Colori: Verde (DEX netto positivo), Rosso (DEX netto negativo).

    Interpretazione (esposizione aggregata dell'open interest, NON dei dealer):
    - DEX > 0: a quello strike l'OI e' net-long delta (prevale il delta delle call).
    - DEX < 0: a quello strike l'OI e' net-short delta (prevale il delta delle put).

    Args:
        df_dex_profile : DataFrame con colonne ['Strike', 'Net_DEX']
        spot_price     : Prezzo corrente del sottostante
        expiry_label   : Label della scadenza per il titolo del grafico
    """
    range_lower = spot_price * 0.80
    range_upper = spot_price * 1.20
    df_plot = df_dex_profile[
        (df_dex_profile['Strike'] >= range_lower) &
        (df_dex_profile['Strike'] <= range_upper)
    ].copy()

    return _signed_profile_chart(
        df_plot, 'Net_DEX', 'Net DEX',
        KRITERION_THEME['color_dex_pos'], KRITERION_THEME['color_dex_neg'],
        [_spot_level(spot_price)],
        title="Profilo Delta Exposure — DEX",
        subtitle=f"Scadenza {expiry_label} · Net DEX per strike, $ nozionali",
        note="Delta × OI × 100 × Spot · dati entro ±20% dallo spot",
        height=height, compact=False,
    )


# -----------------------------------------------------------------------------
# 11. VEX PROFILE (Orizzontale)
# -----------------------------------------------------------------------------
def create_vex_profile_chart(df_vex_profile, spot_price, vex_switch_point, expiry_label,
                             height=720):
    """
    Crea il Bar Chart della Vanna Exposure (VEX) per Strike.

    Stile: Bar chart orizzontale (strike su asse Y).
    Colori: Viola (VEX netto positivo), Arancione (VEX netto negativo).
    Questi colori sono deliberatamente diversi dal GEX (verde/rosso) per
    distinguere visivamente le due analisi.

    Interpretazione (esposizione vanna aggregata dell'open interest, NON dei dealer):
    - VEX > 0 a un certo strike: il delta aggregato dell'OI aumenta se la vol sale
      (diminuisce se la vol scende) in quel nodo.
    - VEX < 0 a un certo strike: il delta aggregato dell'OI diminuisce se la vol sale.
    - Il "Vanna Flip" è il livello di prezzo (zero-vanna, ricalcolato al
      variare dello spot) dove l'esposizione vanna netta cambia segno.

    Args:
        df_vex_profile    : DataFrame con colonne ['Strike', 'Net_VEX']
        spot_price        : Prezzo corrente del sottostante
        vex_switch_point  : Strike dello zero crossing VEX (o None)
        expiry_label      : Label della scadenza per il titolo del grafico
    """
    range_lower = spot_price * 0.80
    range_upper = spot_price * 1.20
    df_plot = df_vex_profile[
        (df_vex_profile['Strike'] >= range_lower) &
        (df_vex_profile['Strike'] <= range_upper)
    ].copy()

    levels = [_spot_level(spot_price)]
    # Vanna Flip (zero-vanna ricalcolato al variare dello spot — linea gialla tratteggiata, stile Gamma Flip)
    if vex_switch_point is not None:
        levels.append(_flip_level(vex_switch_point, 'Vanna Flip'))

    return _signed_profile_chart(
        df_plot, 'Net_VEX', 'Net VEX',
        KRITERION_THEME['color_vex_pos'], KRITERION_THEME['color_vex_neg'], levels,
        title="Profilo Vanna Exposure — VEX",
        subtitle=f"Scadenza {expiry_label} · Net VEX per strike, $ nozionali",
        note="Vanna × OI × 100 × Spot × 1% · dati entro ±20% dallo spot",
        height=height, compact=False,
    )
