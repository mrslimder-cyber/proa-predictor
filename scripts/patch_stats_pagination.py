"""
Parchea proa-web/lib/stats.ts y scraper/liveticker_pdf.py.

  1) stats.ts: la API de Supabase corta TODA consulta a 1000 filas (db-max-rows);
     .range(0, 9999) no lo evita. Las filas de player_game_stats de una temporada
     (~40 por partido) superan eso enseguida, asi que lideres, plantillas y
     medias salian de una muestra recortada. Ahora se pagina de 1000 en 1000
     y los .in() se trocean.
  2) stats.ts: los playoffs de las temporadas historicas se sumaban a la
     clasificacion (un equipo de playoffs sumaba mas de 34 partidos). Ahora solo
     cuenta la liga regular: partidos hasta que algun equipo llega a 2*(N-1).
  3) liveticker_pdf.py: usaba formulas de Four Factors antiguas (FTA/FGA, sin
     0,96); ahora delega en features/formulas.py como el resto del proyecto.

Uso (raiz del repo):  python scripts/patch_stats_pagination.py
Hace .bak y no toca nada si algun fragmento no aparece exactamente una vez.
Despues:  python scripts/backfill_four_factors.py
"""
import re
import sys
from pathlib import Path


def load(p):
    p = Path(p)
    if not p.exists():
        sys.exit(f"No encuentro {p}. Ejecuta desde la raiz del repo.")
    return p, p.read_text(encoding="utf-8").replace("\r\n", "\n")


def sub_once(text, pattern, repl, label):
    new, n = re.subn(pattern, lambda m: repl, text, flags=re.DOTALL)
    if n != 1:
        sys.exit(f"[ERROR] '{label}': esperaba 1 coincidencia y hay {n}. No se ha modificado nada.")
    return new


p_ts, ts = load("proa-web/lib/stats.ts")
p_lt, lt = load("scraper/liveticker_pdf.py")
if "fetchAllRows" in ts:
    sys.exit("stats.ts ya estaba parcheado. No hago nada.")

NEW_BLOCK = '''const PAGE = 1000; // db-max-rows de Supabase
const IN_CHUNK = 150; // ids por .in(), para no pasarse de longitud de URL

async function fetchAllRows<T>(
  run: (from: number, to: number) => PromiseLike<{ data: any[] | null }>
): Promise<T[]> {
  const out: T[] = [];
  for (let from = 0; ; from += PAGE) {
    const { data } = await run(from, from + PAGE - 1);
    if (!data || data.length === 0) break;
    out.push(...(data as T[]));
    if (data.length < PAGE) break;
  }
  return out;
}

async function fetchByGameIds<T>(table: string, gameIds: number[]): Promise<T[]> {
  const out: T[] = [];
  for (let i = 0; i < gameIds.length; i += IN_CHUNK) {
    const chunk = gameIds.slice(i, i + IN_CHUNK);
    out.push(
      ...(await fetchAllRows<T>((from, to) =>
        supabase.from(table).select("*").in("game_id", chunk).order("id", { ascending: true }).range(from, to)
      ))
    );
  }
  return out;
}

/**
 * Solo liga regular: la liga es doble vuelta (2*(N-1) partidos por equipo).
 * Los partidos de un equipo que ya cumplio su calendario son playoffs y no
 * cuentan en clasificacion, lideres ni medias.
 */
function keepRegularSeason(games: Game[]): Game[] {
  const teams = new Set<number>();
  for (const g of games) {
    teams.add(g.home_team_id);
    teams.add(g.away_team_id);
  }
  const maxPerTeam = 2 * (teams.size - 1);
  const count = new Map<number, number>();
  const sorted = [...games].sort(
    (a, b) => new Date(a.date).getTime() - new Date(b.date).getTime() || a.id - b.id
  );
  return sorted.filter((g) => {
    const h = count.get(g.home_team_id) ?? 0;
    const a = count.get(g.away_team_id) ?? 0;
    if (h >= maxPerTeam || a >= maxPerTeam) return false;
    count.set(g.home_team_id, h + 1);
    count.set(g.away_team_id, a + 1);
    return true;
  });
}

async function getSeasonGames(season: string): Promise<Game[]> {
  const rows = await fetchAllRows<Game>((from, to) =>
    supabase
      .from("games")
      .select("*")
      .eq("season", season)
      .eq("status", "final")
      .order("id", { ascending: true })
      .range(from, to)
  );
  return keepRegularSeason(rows);
}

async function getTeamStatsForGames(gameIds: number[]): Promise<TeamGameStats[]> {
  return fetchByGameIds<TeamGameStats>("team_game_stats", gameIds);
}

async function getPlayerStatsForGames(gameIds: number[]): Promise<PlayerGameStats[]> {
  return fetchByGameIds<PlayerGameStats>("player_game_stats", gameIds);
}

'''
ts = sub_once(ts, r"async function getSeasonGames\(.*?\n(?=export async function getTeamsById)", NEW_BLOCK, "bloque getSeasonGames..getPlayerStats")

lt = sub_once(
    lt,
    r"def four_factors\(own: dict, opp: dict\) -> dict:\n.*?\n    \}\n",
    '''def four_factors(own: dict, opp: dict) -> dict:
    # Misma formula que el resto del proyecto (features/formulas.py).
    from features.formulas import four_factors as _ff, FOUR_FACTOR_KEYS
    return dict(zip(FOUR_FACTOR_KEYS, _ff(own, opp)))
''',
    "four_factors en liveticker_pdf.py",
)

for p, new in ((p_ts, ts), (p_lt, lt)):
    p.with_suffix(p.suffix + ".bak").write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    p.write_text(new, encoding="utf-8")
    print(f"OK: {p} parcheado (copia en {p.name}.bak)")
