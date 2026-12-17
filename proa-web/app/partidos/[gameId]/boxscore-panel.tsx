"use client";

import { useState } from "react";
import type { TeamGameStats, GameInsightRow } from "@/lib/supabase";

// Para estas stats, un valor MÁS BAJO es mejor (todas las demás: más alto = mejor).
const LOWER_IS_BETTER = new Set<string>(["tov", "pf"]);

type Shoot = { made: number | null; att: number | null };

type RowDef = {
  key: string;
  label: string;
  pct?: boolean;
  get?: (s: TeamGameStats) => number | null; // stats calculadas
  shoot?: (s: TeamGameStats) => Shoot; // líneas de tiro: se muestran "anotados/intentados" + %
};

const ratio = (made: number | null, att: number | null) =>
  made == null || att == null || att === 0 ? null : made / att;

const sum = (a: number | null, b: number | null) => (a == null || b == null ? null : a + b);

const ROWS: RowDef[] = [
  { key: "pts", label: "Puntos" },
  {
    key: "fg",
    label: "Tiros de campo",
    shoot: (s) => ({ made: sum(s.fg2_made, s.fg3_made), att: sum(s.fg2_att, s.fg3_att) }),
  },
  { key: "fg2", label: "Tiros de 2", shoot: (s) => ({ made: s.fg2_made, att: s.fg2_att }) },
  { key: "fg3", label: "Tiros de 3", shoot: (s) => ({ made: s.fg3_made, att: s.fg3_att }) },
  { key: "ft", label: "Tiros libres", shoot: (s) => ({ made: s.ft_made, att: s.ft_att }) },
  { key: "oreb", label: "Rebotes ofensivos" },
  { key: "dreb", label: "Rebotes defensivos" },
  { key: "reb", label: "Rebotes totales" },
  { key: "ast", label: "Asistencias" },
  { key: "tov", label: "Pérdidas" },
  { key: "stl", label: "Robos" },
  { key: "blk", label: "Tapones" },
  { key: "pf", label: "Faltas" },
  { key: "efg_pct", label: "eFG%", pct: true },
  { key: "tov_pct", label: "% Pérdidas", pct: true },
  { key: "orb_pct", label: "% Rebote ofensivo", pct: true },
  { key: "ft_rate", label: "Ratio tiros libres", pct: true },
];

// Valor numérico con el que se decide qué equipo "gana" la fila.
function compareValue(r: RowDef, s: TeamGameStats): number | null {
  if (r.shoot) {
    const { made, att } = r.shoot(s);
    return ratio(made, att);
  }
  if (r.get) return r.get(s);
  return (s as any)[r.key] as number | null;
}

function winningSide(
  homeVal: number | null,
  awayVal: number | null,
  key: string
): "home" | "away" | null {
  if (homeVal == null || awayVal == null || homeVal === awayVal) return null;
  const lowerBetter = LOWER_IS_BETTER.has(key);
  const homeWins = lowerBetter ? homeVal < awayVal : homeVal > awayVal;
  return homeWins ? "home" : "away";
}

function Cell({ r, s }: { r: RowDef; s: TeamGameStats }) {
  if (r.shoot) {
    const { made, att } = r.shoot(s);
    const p = ratio(made, att);
    return (
      <>
        {made == null || att == null ? "—" : `${made}/${att}`}
        <div style={{ fontSize: 10.5, color: "var(--chalk-dim)", fontWeight: 400 }}>
          {p == null ? "—" : `${(p * 100).toFixed(1)}%`}
        </div>
      </>
    );
  }
  const v = compareValue(r, s);
  if (v == null) return <>—</>;
  return <>{r.pct ? `${(v * 100).toFixed(1)}%` : String(v)}</>;
}

export function BoxscorePanel({
  homeStats,
  awayStats,
  homeName,
  awayName,
  insight,
}: {
  homeStats: TeamGameStats | null;
  awayStats: TeamGameStats | null;
  homeName: string;
  awayName: string;
  insight: GameInsightRow | null;
}) {
  const [showSummary, setShowSummary] = useState(false);

  if (!homeStats || !awayStats) {
    return (
      <div className="panel">
        <div className="section-title">
          <span className="dot" /> Estadísticas del partido
        </div>
        <p style={{ color: "var(--chalk-dim)", fontSize: 14 }}>
          Todavía no hay boxscore detallado guardado para este partido.
        </p>
      </div>
    );
  }

  const winnerSide = insight?.key_factors?.[0]?.favors;
  const winnerName = winnerSide === "away" ? awayName : homeName;

  return (
    <div className="panel">
      <div className="section-title">
        <span className="dot" /> Estadísticas del partido
      </div>
      <div className="table-scroll">
        <table className="vs-table">
          <thead>
            <tr>
              <th className="num">{homeName}</th>
              <th style={{ textAlign: "center" }}>Estadística</th>
              <th className="num">{awayName}</th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map((r) => {
              const winner = winningSide(
                compareValue(r, homeStats),
                compareValue(r, awayStats),
                r.key
              );
              return (
                <tr key={r.key}>
                  <td className={`num ${winner === "home" ? "stat-win" : ""}`}>
                    <Cell r={r} s={homeStats} />
                  </td>
                  <td style={{ textAlign: "center", color: "var(--chalk-dim)", fontSize: 13 }}>
                    {r.label}
                    {r.shoot && (
                      <div style={{ fontSize: 10.5, color: "var(--chalk-dimmer)" }}>
                        anotados/intentados
                      </div>
                    )}
                  </td>
                  <td className={`num ${winner === "away" ? "stat-win" : ""}`}>
                    <Cell r={r} s={awayStats} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div style={{ marginTop: 18 }}>
        {!insight ? (
          <p style={{ color: "var(--chalk-dim)", fontSize: 13 }}>
            Resumen todavía no generado para este partido (se genera junto al resto
            del pipeline: <code>python -m models.game_insights</code>).
          </p>
        ) : !showSummary ? (
          <button
            className="season-select"
            style={{ cursor: "pointer" }}
            onClick={() => setShowSummary(true)}
          >
            Generar resumen
          </button>
        ) : (
          <div className="stat-pill" style={{ maxWidth: "none", minWidth: 0 }}>
            <div className="label">Por qué ganó {winnerName}</div>
            <p style={{ margin: "8px 0 0", fontSize: 14, lineHeight: 1.5, fontWeight: 400 }}>
              {insight.summary_text}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
