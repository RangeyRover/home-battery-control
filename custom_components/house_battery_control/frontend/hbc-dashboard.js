import {
  LitElement,
  html,
  css,
} from "https://unpkg.com/lit-element@2.4.0/lit-element.js?module";

export class HBCDashboard extends LitElement {
  static get properties() {
    return {
      data: { type: Object },
      synthetic_outlook: { type: Object },
      hass: { type: Object },
    };
  }

  constructor() {
    super();
    this.data = {};
    this.synthetic_outlook = null;
    this._outlookInterval = null;
  }

  connectedCallback() {
    super.connectedCallback();
    this._fetchOutlook();
    this._outlookInterval = setInterval(() => this._fetchOutlook(), 60000);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    if (this._outlookInterval) clearInterval(this._outlookInterval);
  }

  async _fetchOutlook() {
    try {
      if (!this.hass) return;
      const resp = await this.hass.fetchWithAuth("/hbc/api/synthetic_outlook");
      if (resp.ok) {
        const json = await resp.json();
        this.synthetic_outlook = {
          analog_days: json.synthetic_analog_days || [],
          pricing_curve: json.synthetic_pricing_curve || [],
          export_curve: json.synthetic_export_curve || [],
          load_curve: json.synthetic_load_curve || [],
        };
      }
    } catch (e) {
      console.warn("Failed to fetch synthetic outlook", e);
    }
  }

  _calculateSummaryStats() {
    const plan = this.data.plan || [];
    if (plan.length === 0) {
      return { avgImport: "0.00", avgExport: "0.00", totalPV: "0.0", totalLoad: "0.0" };
    }

    const parseNum = (str) => parseFloat(String(str).replace(/[^0-9.-]+/g, "")) || 0;

    let sumImport = 0;
    let sumExport = 0;
    let sumPVKw = 0;
    let sumLoadKw = 0;

    plan.forEach((r) => {
      sumImport += parseNum(r["Import Rate"]);
      sumExport += parseNum(r["Export Rate"]);
      sumPVKw += parseNum(r["PV Forecast"]);
      sumLoadKw += parseNum(r["Load Forecast"]);
    });

    const count = plan.length;
    return {
      avgImport: (sumImport / count).toFixed(2),
      avgExport: (sumExport / count).toFixed(2),
      // kW to kWh over 5-minute intervals (divide by 12)
      totalPV: (sumPVKw / 12).toFixed(1),
      totalLoad: (sumLoadKw / 12).toFixed(1),
    };
  }

  _formatLastUpdate() {
    const raw = this.data.last_update;
    if (!raw) return "—";
    try {
      const d = new Date(raw);
      if (isNaN(d.getTime())) return raw;
      return d.toLocaleString([], { dateStyle: "short", timeStyle: "medium" });
    } catch {
      return raw;
    }
  }

  _renderSolverStat(solverStats, max24h) {
    if (!solverStats || solverStats.solve_seconds === undefined || solverStats.solve_seconds === null) {
      return html`
        <div class="stat">
          <div class="stat-value">—</div>
          <div class="stat-label">Solver</div>
        </div>
      `;
    }
    const solveSec = Number(solverStats.solve_seconds);
    const budgetSec = Number(solverStats.budget_seconds || 30);
    const passes = solverStats.passes !== undefined ? solverStats.passes : 1;
    const outcome = String(solverStats.outcome || "optimal");
    const greenCeiling = Math.min(5.0, 0.5 * budgetSec);

    let colorClass = "solver-green";
    if (outcome !== "optimal" || solveSec >= 0.8 * budgetSec) {
      colorClass = "solver-red";
    } else if (solveSec >= greenCeiling) {
      colorClass = "solver-amber";
    }

    const chipLabel = outcome.toUpperCase();
    const maxStr = max24h !== undefined && max24h !== null ? `${Number(max24h).toFixed(2)}s` : "—";

    return html`
      <div class="stat">
        <div class="stat-value ${colorClass}">${solveSec.toFixed(2)}s <span class="solver-budget">/ ${budgetSec.toFixed(0)}s</span></div>
        <div class="stat-label">
          Solver · <span class="solver-chip ${colorClass}">${chipLabel}</span> · ${passes}p · 24h max ${maxStr}
        </div>
      </div>
    `;
  }

  render() {
    const d = this.data;
    const soc = d.soc !== undefined ? d.soc : 0;
    const solar = d.solar_power !== undefined ? d.solar_power : 0;
    const grid = d.grid_power !== undefined ? d.grid_power : 0;
    const load = d.load_power !== undefined ? d.load_power : 0;
    const battery = d.battery_power !== undefined ? d.battery_power : 0;
    const price = d.current_price !== undefined ? d.current_price : 0;
    const plan = d.plan || [];
    const export_price = d.current_export_price !== undefined ? d.current_export_price : (plan.length > 0 ? parseFloat(plan[0]["Export Rate"] || 0) : 0);
    const import_today = d.import_today !== undefined ? d.import_today : 0;
    const export_today = d.export_today !== undefined ? d.export_today : 0;
    const state = d.state || "IDLE";
    const reason = d.reason || "";
    const noImportPeriods = d.no_import_periods || "";
    const observationMode = d.observation_mode || false;
    const guardActive = d.renewables_guard_active || false;
    const renewablesAvg = d.renewables_avg !== undefined && d.renewables_avg !== null ? d.renewables_avg.toFixed(1) : null;
    const guardTriggers = d.guard_triggers || [];
    const solverStats = d.solver_stats || null;
    const solveMax24h = d.solve_seconds_max_24h;
    const solverDegraded = Boolean(solverStats && solverStats.outcome && solverStats.outcome !== "optimal");
    const summaryStats = this._calculateSummaryStats();

    return html`
      <div class="card">
        <h2>Power Flow</h2>
        <div class="flow-grid">
          <div class="flow-item solar">
            <div class="flow-icon">☀️</div>
            <div class="flow-value">${solar}</div>
            <div class="flow-label">Solar kW</div>
          </div>
          <div class="flow-item grid-item">
            <div class="flow-icon">🔌</div>
            <div class="flow-value">${grid}</div>
            <div class="flow-label">Grid kW</div>
          </div>
          <div class="flow-item battery-item">
            <div class="flow-icon">⚡</div>
            <div class="flow-value">${battery}</div>
            <div class="flow-label">Battery kW</div>
          </div>
          <div class="flow-item house">
            <div class="flow-icon">🏠</div>
            <div class="flow-value">${load}</div>
            <div class="flow-label">House kW</div>
          </div>
          <div class="flow-item soc-item">
            <div class="flow-icon">🔋</div>
            <div class="flow-value">${soc}%</div>
            <div class="flow-label">SoC</div>
          </div>
        </div>
      </div>
      <div class="card">
        <div class="status-grid">
          <div class="stat">
            <div class="stat-value">${price}</div>
            <div class="stat-label">Import c/kWh</div>
          </div>
          <div class="stat">
            <div class="stat-value">${export_price}</div>
            <div class="stat-label">Export c/kWh</div>
          </div>
          <div class="stat">
            <div class="stat-value">${import_today}</div>
            <div class="stat-label">Import kWh</div>
          </div>
          <div class="stat">
            <div class="stat-value">${export_today}</div>
            <div class="stat-label">Export kWh</div>
          </div>
          <div class="stat">
            <div class="state-badge">${state}</div>
            <div class="stat-label">${reason}</div>
          </div>
          ${this._renderSolverStat(solverStats, solveMax24h)}
        </div>
      </div>
      ${(noImportPeriods || observationMode || guardActive || solverDegraded) ? html`
      <div class="constraints-bar">
        ${observationMode ? html`<span class="constraint-badge observation">👁 Observation Mode</span>` : ''}
        ${noImportPeriods ? html`<span class="constraint-badge no-import">🚫 No-Import: ${noImportPeriods}</span>` : ''}
        ${guardActive ? html`<span class="constraint-badge renewables">⚡ Low Renewables: ${renewablesAvg}% — ${guardTriggers.join(', ')}</span>` : ''}
        ${solverDegraded ? html`<span class="constraint-badge solver-alert">⏱ Solver ${solverStats.outcome === 'timeout' ? 'Timeout' : 'No Plan'}: ${solverStats.detail || 'Safe self-consumption'}</span>` : ''}
      </div>
      ` : ''}
      <div class="card">
        <h2>24-Hour Forecast Summary</h2>
        <div class="status-grid">
          <div class="stat">
            <div class="stat-value">${summaryStats.avgImport}</div>
            <div class="stat-label">Avg Import c/kWh</div>
          </div>
          <div class="stat">
            <div class="stat-value">${summaryStats.avgExport}</div>
            <div class="stat-label">Avg Export c/kWh</div>
          </div>
          <div class="stat">
            <div class="stat-value">${summaryStats.totalPV}</div>
            <div class="stat-label">Total Gen kWh</div>
          </div>
          <div class="stat">
            <div class="stat-value">${summaryStats.totalLoad}</div>
            <div class="stat-label">Total Load kWh</div>
          </div>
          <div class="stat">
            <div class="stat-value">${(d.acquisition_cost || 0).toFixed(2)}</div>
            <div class="stat-label">Acq Cost c/kWh</div>
          </div>
        </div>
      </div>
      <div class="meta" style="text-align: center; padding: 8px 0; opacity: 0.6; font-size: 0.85em;">
        Plan last ran: ${this._formatLastUpdate()}${solverStats && solverStats.solve_seconds !== undefined ? ` (solve: ${Number(solverStats.solve_seconds).toFixed(2)}s / ${Number(solverStats.budget_seconds || 30).toFixed(0)}s, ${solverStats.outcome || 'optimal'})` : ''}
      </div>

      <div class="card outlook-tab">
        <h2>Tomorrow's Outlook (Synthetic)</h2>
        <div class="outlook-statistics">
          ${this._renderOutlook()}
        </div>
      </div>
    `;
  }

  _renderOutlook() {
    const outlook = this.synthetic_outlook || this.data.synthetic_outlook;
    if (!outlook || !outlook.analog_days || outlook.analog_days.length === 0) {
      return html`<p style="color: #8888aa; text-align: center;">Awaiting synthetic generation...</p>`;
    }

    const renderChartWithScale = (title, curve, colorTitle, colorBarDefault) => {
      if (!curve || curve.length === 0) {
        return html`
          <div>
            <h3 style="color: ${colorTitle}; margin-bottom: 4px; font-size: 14px;">${title}</h3>
            <div style="height: 50px; border-bottom: 1px solid #2a2a5e; padding-bottom: 4px; color: #888;">No data</div>
          </div>
        `;
      }
      const max = Math.max(...curve);
      const min = Math.min(...curve);
      return html`
        <div>
          <div style="display: flex; justify-content: space-between; align-items: baseline;">
            <h3 style="color: ${colorTitle}; margin-bottom: 4px; font-size: 14px;">${title}</h3>
            <span style="font-size: 11px; color: #8888aa;">Min: ${min.toFixed(1)} | Max: ${max.toFixed(1)}</span>
          </div>
          <div style="position: relative; height: 50px; border-bottom: 1px solid #2a2a5e; padding-bottom: 4px;">
            <div style="position: absolute; top: 0; right: 0; font-size: 10px; color: #555577;">${max.toFixed(1)}</div>
            <div style="position: absolute; bottom: 4px; right: 0; font-size: 10px; color: #555577;">${min.toFixed(1)}</div>
            <div style="display: flex; gap: 2px; height: 100%; align-items: flex-end; margin-right: 30px;">
              ${this._renderSparkline(curve, colorBarDefault)}
            </div>
          </div>
          <div style="display: flex; justify-content: space-between; margin-right: 30px; margin-top: 4px; font-size: 10px; color: #555577;">
            <span>00:00</span>
            <span>06:00</span>
            <span>12:00</span>
            <span>18:00</span>
            <span>24:00</span>
          </div>
        </div>
      `;
    };

    return html`
      <div style="display: flex; gap: 20px;">
        <div style="flex: 1;">
          <h3 style="color: #00d4ff; margin-bottom: 8px; font-size: 14px;">Selected Analog Days</h3>
          <ul style="list-style: none; padding: 0; margin: 0; color: #e0e0e0; font-size: 14px;">
            ${outlook.analog_days.map((day) => html`<li style="padding: 4px 0; border-bottom: 1px solid #2a2a5e;">${day.date ? new Date(day.date).toLocaleDateString() : day} (Yield: ${day.pv_yield ? day.pv_yield.toFixed(1) : '?'} kWh)</li>`)}
          </ul>
        </div>
        <div style="flex: 2; display: flex; flex-direction: column; gap: 10px;">
          ${renderChartWithScale("Import Price Curve (c/kWh)", outlook.pricing_curve, "#00d4ff", "#ff4444")}
          ${renderChartWithScale("Export Price Curve (c/kWh)", outlook.export_curve, "#00ff88", "#00ff88")}
          ${renderChartWithScale("Load Profile (W)", outlook.load_curve, "#ffaa00", "#ffaa00")}
        </div>
      </div>
    `;
  }

  _renderSparkline(curve, defaultColor = null) {
    const max = Math.max(...curve, 1);
    const min = Math.min(...curve, 0);
    const range = max - min;

    return curve.map((val, i) => {
      const heightPct = range === 0 ? 50 : ((val - min) / range) * 100;
      const displayHeight = Math.max(heightPct, 5);
      const isNegative = val < 0;
      let color = isNegative ? "#00ff88" : "#ff4444";
      if (defaultColor && !isNegative) {
        color = defaultColor;
      }

      return html`
        <div style="flex: 1; min-width: 1px; height: ${displayHeight}%; background: ${color}; opacity: 0.8;" title="Index: ${i}, Price: ${val.toFixed(1)}"></div>
      `;
    });
  }

  static get styles() {
    return css`
      :host {
        display: block;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      }
      .card {
        background: #1a1a3e;
        border-radius: 12px;
        padding: 20px;
        margin-bottom: 16px;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.4);
        color: #e0e0e0;
      }
      h2 {
        color: #00d4ff;
        margin: 0 0 16px;
        font-size: 18px;
        font-weight: 500;
        user-select: none;
      }

      /* Power Flow Grid */
      .flow-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
        gap: 12px;
      }
      .flow-item {
        background: #12122a;
        border-radius: 10px;
        padding: 16px;
        text-align: center;
        border: 1px solid #2a2a5e;
        transition: transform 0.2s;
      }
      .flow-item:hover {
        transform: translateY(-2px);
      }
      .flow-icon {
        font-size: 28px;
        margin-bottom: 8px;
      }
      .flow-value {
        font-size: 28px;
        font-weight: 700;
        color: #00d4ff;
      }
      .flow-label {
        font-size: 12px;
        color: #8888aa;
        margin-top: 4px;
      }
      .solar .flow-value {
        color: #ffd700;
      }
      .battery-item .flow-value {
        color: #00ff88;
      }

      /* Status Grid */
      .status-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
        gap: 12px;
      }
      .stat {
        text-align: center;
      }
      .stat-value {
        font-size: 24px;
        font-weight: 700;
        color: #00d4ff;
      }
      .stat-value.solver-green {
        color: #00ff88;
      }
      .stat-value.solver-amber {
        color: #ffaa00;
      }
      .stat-value.solver-red {
        color: #ff4444;
      }
      .solver-budget {
        font-size: 13px;
        font-weight: 500;
        color: #8888aa;
      }
      .solver-chip {
        display: inline-block;
        padding: 1px 6px;
        border-radius: 8px;
        font-size: 10px;
        font-weight: 700;
        color: #0f0f23;
        background: #00ff88;
      }
      .solver-chip.solver-amber {
        background: #ffaa00;
      }
      .solver-chip.solver-red {
        background: #ff4444;
        color: #fff;
      }
      .stat-label {
        font-size: 12px;
        color: #8888aa;
        margin-top: 4px;
      }
      .state-badge {
        display: inline-block;
        padding: 6px 16px;
        border-radius: 20px;
        background: linear-gradient(135deg, #00d4ff, #0088cc);
        color: #0f0f23;
        font-weight: 700;
        font-size: 14px;
      }

      /* Active Constraints Bar */
      .constraints-bar {
        display: flex;
        gap: 10px;
        flex-wrap: wrap;
        padding: 8px 0;
      }
      .constraint-badge {
        display: inline-block;
        padding: 6px 14px;
        border-radius: 16px;
        font-size: 13px;
        font-weight: 600;
      }
      .constraint-badge.no-import {
        background: linear-gradient(135deg, #ff8c00, #cc6600);
        color: #fff;
      }
      .constraint-badge.observation {
        background: linear-gradient(135deg, #ff4444, #cc0000);
        color: #fff;
      }
      .constraint-badge.renewables {
        background: linear-gradient(135deg, #ffa726, #ef6c00);
        color: #fff;
      }
      .constraint-badge.solver-alert {
        background: linear-gradient(135deg, #ff4444, #b71c1c);
        color: #fff;
      }
      .meta {
        color: #e0e0e0;
      }
    `;
  }
}

customElements.define("hbc-dashboard", HBCDashboard);
