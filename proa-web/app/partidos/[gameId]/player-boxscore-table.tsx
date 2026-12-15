import type { PlayerBoxscoreRow } from "@/lib/stats";

type MA = { made: number | null; att: number | null };

const fg = (p: PlayerBoxscoreRow): MA => ({
  made: p.fg2_made == null || p.fg3_made == null ? null : p.fg2_made + p.fg3_made,
  att: p.fg2_att == null || p.fg3_att == null ? null : p.fg2_att + p.fg3_att,
});
const t3 = (p: PlayerBoxscoreRow): MA => ({ made: p.fg3_made, att: p.fg3_att });
const ft = (p: PlayerBoxscoreRow): MA => ({ made: p.ft_made, att: p.ft_att });

const show = (v: MA) => (v.made == null || v.att == null ? "—" : `${v.made}/${v.att}`);

function total(players: PlayerBoxscoreRow[], get: (p: PlayerBoxscoreRow) => MA): MA {
  let made = 0;
  let att = 0;
  let any = false;
  for (const p of players) {
    const v = get(p);
    if (v.made == null || v.att == null) continue;
    made += v.made;
    att += v.att;
    any = true;
  }
  return any ? { made, att } : { made: null, att: null };
}

const sumField = (players: PlayerBoxscoreRow[], k: keyof PlayerBoxscoreRow) =>
  players.reduce((a, p) => a + (Number(p[k]) || 0), 0);

export function PlayerBoxscoreTable({
  teamName,
  players,
}: {
  teamName: string;
  players: PlayerBoxscoreRow[];
}) {
  return (
    <div className="panel">
      <div className="section-title">
        <span className="dot" /> {teamName} — jugadores
      </div>
      {players.length === 0 ? (
        <p style={{ color: "var(--chalk-dim)", fontSize: 13.5 }}>
          Sin estadísticas de jugadores guardadas para este partido.
        </p>
      ) : (
        <div className="table-scroll">
          <table style={{ minWidth: 640 }}>
            <thead>
              <tr>
                <th>Jugador</th>
                <th className="num">Min</th>
                <th className="num">Pts</th>
                <th className="num">TC</th>
                <th className="num">T3</th>
                <th className="num">TL</th>
                <th className="num">Reb</th>
                <th className="num">Ast</th>
                <th className="num">Rob</th>
                <th className="num">Tap</th>
                <th className="num">BP</th>
                <th className="num">Val</th>
              </tr>
            </thead>
            <tbody>
              {players.map((p) => (
                <tr key={p.id}>
                  <td>{p.playerName}</td>
                  <td className="num">{p.minutes != null ? p.minutes.toFixed(0) : "—"}</td>
                  <td className="num">{p.pts ?? "—"}</td>
                  <td className="num">{show(fg(p))}</td>
                  <td className="num">{show(t3(p))}</td>
                  <td className="num">{show(ft(p))}</td>
                  <td className="num">{p.reb ?? "—"}</td>
                  <td className="num">{p.ast ?? "—"}</td>
                  <td className="num">{p.stl ?? "—"}</td>
                  <td className="num">{p.blk ?? "—"}</td>
                  <td className="num">{p.tov ?? "—"}</td>
                  <td className="num">{p.valuation ?? "—"}</td>
                </tr>
              ))}
              <tr style={{ fontWeight: 700 }}>
                <td>Total</td>
                <td className="num" />
                <td className="num">{sumField(players, "pts")}</td>
                <td className="num">{show(total(players, fg))}</td>
                <td className="num">{show(total(players, t3))}</td>
                <td className="num">{show(total(players, ft))}</td>
                <td className="num">{sumField(players, "reb")}</td>
                <td className="num">{sumField(players, "ast")}</td>
                <td className="num">{sumField(players, "stl")}</td>
                <td className="num">{sumField(players, "blk")}</td>
                <td className="num">{sumField(players, "tov")}</td>
                <td className="num">{sumField(players, "valuation")}</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
