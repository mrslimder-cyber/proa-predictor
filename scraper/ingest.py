"""
Orquesta el scraping y vuelca todo en la base de datos.

Fuente UNICA para todas las temporadas: RealGM (scraper/realgm_scraper.py).

CAMBIOS DE ESTA VERSION (revision de diciembre):
  1. LOCAL/VISITANTE: RealGM mantiene la orientacion "original" del calendario
     en partidos cuyo Heimrecht se intercambio (p. ej. Koln-Paderborn, Koln-
     Kirchheim, Wolmirstedt-Paderborn). El boxscore SI sabe quien jugo en casa
     (team_game_stats.is_home), pero games.home_team_id/away_team_id se
     quedaban con la orientacion del calendario mientras home_score/away_score
     venian del boxscore -> el marcador quedaba asignado al equipo contrario
     (un equipo "ganaba" un partido que habia perdido). Ahora el boxscore
     manda: al descargarlo se corrige la orientacion del partido, y
     reconcile_games() repara cualquier partido ya guardado.
  2. DUPLICADOS: RealGM llego a listar dos veces el mismo partido (misma
     fecha, local y visitante, ids distintos). Se descartan al ingerir y
     reconcile_games() borra los que ya estuvieran en la BD.
  3. APLAZADOS: los partidos aun no finalizados actualizan fecha y
     orientacion en cada ingesta (antes solo se actualizaba el estado).
  5. PUNTOS: el total de equipo de RealGM a veces no cuadra con sus
     jugadores; ahora puntos de equipo = suma de puntos de jugadores, y el
     marcador del partido sale de ahi.
  4. SEGUNDA VUELTA: si dos partidos de la misma pareja (temporada actual)
     tienen la MISMA orientacion y uno ya esta verificado por boxscore, el
     otro es necesariamente el contrario -> se corrige.

Uso:
    python -m scraper.ingest                      # TODO el historico + la actual
    python -m scraper.ingest --season 2025-2026    # solo esa temporada
    python -m scraper.ingest --reconcile           # solo reparar la BD, sin scrapear
"""
import argparse
from collections import defaultdict

from sqlalchemy import func
from tqdm import tqdm

from config import ALL_SEASONS, CURRENT_SEASON
from db.database import get_session, init_db
from db.models import Game, Team, TeamGameStats, PlayerGameStats, Prediction, TeamRating
from scraper.realgm_scraper import get_season_games, get_boxscore
from scraper.bridge import backfill_new_teams
from features.formulas import apply_four_factors


def upsert_teams(session, games: list[dict], season: str):
    """Una fila por equipo (clave = id de RealGM), no una fila por
    (equipo, temporada)."""
    existing = {t.id: t for t in session.query(Team).all()}
    seen = set()
    for g in games:
        for team_id, name in (
            (g["home_team_id"], g["home_team_name"]),
            (g["away_team_id"], g["away_team_name"]),
        ):
            if team_id in seen:
                continue
            seen.add(team_id)
            slug = name.lower().replace(" ", "-")
            if team_id in existing:
                team = existing[team_id]
                team.name = name
                team.slug = slug
                team.season = season
            else:
                team = Team(id=team_id, name=name, slug=slug, season=season)
                session.add(team)
                existing[team_id] = team


def _dedupe_games(games: list[dict]) -> list[dict]:
    """Descarta partidos repetidos (misma fecha, local y visitante). Si uno
    de los repetidos esta finalizado, se conserva ese."""
    ordered = sorted(games, key=lambda g: (g["status"] != "final", g["game_id"]))
    seen, out = set(), []
    for g in ordered:
        key = (g["date"].date(), g["home_team_id"], g["away_team_id"])
        if key in seen:
            continue
        seen.add(key)
        out.append(g)
    return sorted(out, key=lambda g: g["date"])


def _align_points_to_players(box: dict) -> None:
    """Los puntos de equipo pasan a ser la SUMA de los puntos de sus jugadores
    (RealGM a veces publica un total de equipo distinto, p. ej. 58 con
    jugadores que suman 56). Asi nadie pierde puntos y todo cuadra. El
    marcador del partido se recalcula con esos totales."""
    by_team = {}
    for p in box["player_stats"]:
        if p.get("pts") is not None:
            by_team[p["team_id"]] = by_team.get(p["team_id"], 0) + p["pts"]
    for ts in box["team_stats"]:
        total = by_team.get(ts["team_id"], 0)
        if total > 0:
            ts["pts"] = total
    home = next((t for t in box["team_stats"] if t["is_home"]), None)
    away = next((t for t in box["team_stats"] if not t["is_home"]), None)
    if home and away and home["pts"] is not None and away["pts"] is not None:
        box["home_score"], box["away_score"] = home["pts"], away["pts"]


def _orient_from_box(game_row, box: dict) -> bool:
    """El boxscore decide quien es local. Devuelve True si hubo que girar."""
    home_ts = next((t for t in box["team_stats"] if t["is_home"]), None)
    away_ts = next((t for t in box["team_stats"] if not t["is_home"]), None)
    if home_ts is None or away_ts is None:
        return False
    if game_row.home_team_id == home_ts["team_id"]:
        return False
    game_row.home_team_id, game_row.away_team_id = home_ts["team_id"], away_ts["team_id"]
    return True


def run(season: str, only_new: bool = True):
    """Ingesta de UNA temporada (historica o la actual)."""
    init_db()

    print(f"Descargando calendario de la temporada {season} (RealGM)...")
    games = get_season_games(season)
    raw = len(games)
    games = _dedupe_games(games)
    print(f"  {len(games)} partidos encontrados"
          + (f" ({raw - len(games)} duplicados descartados)." if raw != len(games) else "."))
    if not games:
        print("  Nada que ingerir todavia para esta temporada.")
        return

    with get_session() as session:
        upsert_teams(session, games, season)
        session.flush()

        # 1) Metadatos de TODOS los partidos (incluye los pendientes).
        for g in games:
            existing = session.get(Game, g["game_id"])
            if existing is None:
                session.add(Game(
                    id=g["game_id"], season=season, date=g["date"],
                    home_team_id=g["home_team_id"], away_team_id=g["away_team_id"],
                    home_score=None, away_score=None, status=g["status"],
                ))
            elif existing.status == "final":
                # Un partido ya finalizado (RealGM o PDF del Liveticker) no se
                # degrada ni se reorienta desde el calendario: manda su boxscore.
                if g["status"] == "final":
                    existing.status = "final"
            else:
                # Pendiente: puede haberse aplazado o cambiado de sede.
                existing.status = g["status"]
                existing.date = g["date"]
                existing.home_team_id = g["home_team_id"]
                existing.away_team_id = g["away_team_id"]
        session.flush()

        # 2) Boxscores nuevos.
        finished = [g for g in games if g["status"] == "final" and g["boxscore_url"]]
        existing_stats_ids = {
            row[0] for row in session.query(TeamGameStats.game_id).distinct().all()
        }
        to_scrape = [g for g in finished if not only_new or g["game_id"] not in existing_stats_ids]
        pending = len(games) - len(finished)
        print(f"  {len(to_scrape)} boxscores nuevos por descargar (de {len(finished)} finalizados, "
              f"{pending} aun sin jugar o sin boxscore publicado todavia por RealGM).")

        for g in tqdm(to_scrape, desc=f"Boxscores {season}"):
            try:
                box = get_boxscore(g["boxscore_url"])
            except Exception as e:
                print(f"  [WARN] fallo en boxscore del partido {g['game_id']}: {e}")
                continue

            if not box["team_stats"]:
                print(f"  [WARN] boxscore de equipo vacio para el partido {g['game_id']} "
                      f"({g['boxscore_url']}) -- se reintentara en la proxima ejecucion.")
                continue

            _align_points_to_players(box)
            game_row = session.get(Game, g["game_id"])
            # Orientacion ANTES de asignar marcador: home_score es el del
            # equipo local segun el boxscore.
            if _orient_from_box(game_row, box):
                print(f"  [FIX] partido {g['game_id']}: local/visitante invertido en el calendario, "
                      f"corregido segun el boxscore.")
            if box["home_score"] is not None and box["away_score"] is not None:
                game_row.home_score = box["home_score"]
                game_row.away_score = box["away_score"]

            # Four Factors siempre con las formulas de Oliver (features/formulas.py).
            apply_four_factors(box["team_stats"])
            for ts in box["team_stats"]:
                session.merge(TeamGameStats(game_id=g["game_id"], **ts))
            for ps in box["player_stats"]:
                session.add(PlayerGameStats(game_id=g["game_id"], **ps))

    print(f"Ingesta de {season} completada.")


def reconcile_games() -> dict:
    """
    Repara la tabla games a partir de lo que ya hay guardado (idempotente):
      a) partidos finalizados cuyo local/visitante no coincide con
         team_game_stats.is_home -> se gira (y se borra su insight, que se
         calculo con el ganador equivocado);
      b) partidos pendientes duplicados (misma temporada, fecha, local y
         visitante) -> se borran con sus predicciones y ratings;
      c) temporada actual: pareja con exactamente 2 partidos con la misma
         orientacion y uno verificado por boxscore -> se gira el pendiente.
    """
    from db.models import GameInsight
    init_db()
    summary = {"swapped": [], "deleted_dupes": [], "flipped_pending": [], "points_fixed": []}

    with get_session() as session:
        box_home = {
            gid: tid for gid, tid in
            session.query(TeamGameStats.game_id, TeamGameStats.team_id)
            .filter(TeamGameStats.is_home.is_(True)).all()
        }
        games = session.query(Game).all()

        # a) finalizados con orientacion distinta a la del boxscore
        for g in games:
            real_home = box_home.get(g.id)
            if g.status == "final" and real_home is not None and real_home == g.away_team_id:
                g.home_team_id, g.away_team_id = g.away_team_id, g.home_team_id
                summary["swapped"].append(g.id)
        if summary["swapped"]:
            session.query(GameInsight).filter(GameInsight.game_id.in_(summary["swapped"])) \
                .delete(synchronize_session=False)

        # b) duplicados pendientes
        groups = defaultdict(list)
        for g in games:
            if g.status != "final":
                groups[(g.season, g.date.date(), g.home_team_id, g.away_team_id)].append(g)
        for dupes in groups.values():
            if len(dupes) < 2:
                continue
            dupes.sort(key=lambda x: x.id)
            for extra in dupes[1:]:
                session.query(Prediction).filter(Prediction.game_id == extra.id).delete(synchronize_session=False)
                session.query(TeamRating).filter(TeamRating.game_id == extra.id).delete(synchronize_session=False)
                session.delete(extra)
                summary["deleted_dupes"].append(extra.id)
        session.flush()

        # c) segunda vuelta de la temporada actual
        deleted = set(summary["deleted_dupes"])
        pairs = defaultdict(list)
        for g in games:
            if g.season == CURRENT_SEASON and g.id not in deleted:
                pairs[frozenset((g.home_team_id, g.away_team_id))].append(g)
        for pair_games in pairs.values():
            if len(pair_games) != 2:
                continue
            a, b = pair_games
            if (a.home_team_id, a.away_team_id) != (b.home_team_id, b.away_team_id):
                continue
            verified = [x for x in (a, b) if x.status == "final" and x.id in box_home]
            pending = [x for x in (a, b) if x.status != "final"]
            if len(verified) == 1 and len(pending) == 1:
                p = pending[0]
                p.home_team_id, p.away_team_id = p.away_team_id, p.home_team_id
                summary["flipped_pending"].append(p.id)

    # d) puntos de equipo = suma de puntos de jugadores; marcador = puntos de equipo
    with get_session() as session:
        sums = {
            (gid, tid): tot for gid, tid, tot in
            session.query(PlayerGameStats.game_id, PlayerGameStats.team_id, func.sum(PlayerGameStats.pts))
            .group_by(PlayerGameStats.game_id, PlayerGameStats.team_id).all()
        }
        for ts in session.query(TeamGameStats).all():
            tot = sums.get((ts.game_id, ts.team_id)) or 0
            if tot > 0 and ts.pts != tot:
                ts.pts = int(tot)
                summary["points_fixed"].append(ts.game_id)
        session.flush()
        pts = {(t.game_id, t.team_id): t.pts for t in session.query(TeamGameStats).all()}
        for g in session.query(Game).filter(Game.status == "final").all():
            h, a = pts.get((g.id, g.home_team_id)), pts.get((g.id, g.away_team_id))
            if h is not None and a is not None and (g.home_score, g.away_score) != (h, a):
                g.home_score, g.away_score = h, a
                summary["points_fixed"].append(g.id)

    print(f"[reconcile] puntos alineados con jugadores: {sorted(set(summary['points_fixed']))}")
    print(f"[reconcile] girados por boxscore: {summary['swapped']} | "
          f"duplicados borrados: {summary['deleted_dupes']} | "
          f"pendientes girados: {summary['flipped_pending']}")
    return summary


def run_all_seasons(seasons: list[str] | None = None):
    """Recorre todas las temporadas en orden cronologico. Idempotente."""
    init_db()
    seasons = seasons or ALL_SEASONS
    print(f"=== Ingesta de {len(seasons)} temporadas (RealGM): {', '.join(seasons)} ===\n")
    for season in seasons:
        backfill_new_teams(season)  # hoy es un no-op informativo
        try:
            run(season)
        except Exception as e:
            print(f"[WARN] Fallo ingiriendo la temporada {season}: {e}")
        print()
    reconcile_games()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingesta de partidos a la BD (RealGM).")
    parser.add_argument("--season", default=None,
                        help="Temporada concreta a ingerir (ej. 2025-2026). Si se omite, ingiere TODO.")
    parser.add_argument("--reconcile", action="store_true",
                        help="Solo repara la BD (orientacion, duplicados), sin scrapear.")
    args = parser.parse_args()

    if args.reconcile:
        reconcile_games()
    elif args.season:
        run(args.season)
        reconcile_games()
    else:
        run_all_seasons()
