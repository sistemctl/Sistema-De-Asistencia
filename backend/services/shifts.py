"""Une la entrada y la salida de quien no tiene horas fijas, aunque el turno pase de medianoche.

Las terminales no dicen si una marcación es de entrada o de salida. Se sabe por dos señales: se entra un poco antes de la hora
(6:50) y se sale un poco después (7:10), y los turnos duran casi siempre unas 6 o unas 12 horas. Con eso se busca la combinación
más probable de todas las marcaciones seguidas de la persona. Si falta una y no está claro cuál, el turno queda por revisar:
nunca se inventan horas. Las cifras salen de las marcaciones de julio a diciembre de 2026; al quitar a propósito una marcación a
2.260 parejas de turnos conocidas, el 2 % quedó mal unido. No se usan los turnos habituales de la persona porque empeoran el
resultado: el personal rota."""
from datetime import datetime, timedelta
from functools import lru_cache
from types import SimpleNamespace
from typing import List, Optional

MAX_SHIFT = timedelta(hours=16)   # más de esto entre dos marcaciones no es un turno
SAME_MARK = timedelta(minutes=5)  # la misma persona que marca dos veces seguidas
SURE = 0.8                        # certeza mínima para contar las horas

# Qué tan común es cada tramo de 10 minutos de la hora al entrar y al salir
ENTRY = (.24, .07, .03, .06, .15, .45)
EXIT = (.20, .32, .20, .10, .07, .11)
ALONE = .1     # falta la otra marcación
INSIDE = .08   # marcación en medio de un turno
PAUSE = .3     # salida y regreso en medio de un turno (almuerzo)
NO_REST = .05  # dos turnos casi sin descanso entre ellos, completos o no
REST = timedelta(hours=4)


def _length(time: timedelta) -> float:
    """Qué tan creíble es un turno de esa duración."""
    hours = time.total_seconds() / 3600
    if hours < 1:
        return .02
    if 5.5 <= hours <= 7.75 or 10.75 <= hours <= 13.75:
        return 1
    return .25 if 4 <= hours <= 14.5 else .05


def _inside(times: List[datetime]) -> float:
    """Lo que restan las marcaciones que quedan dentro del turno (sin la primera ni la última)."""
    weight, i = 1.0, 1
    while i < len(times) - 1:
        if i + 1 < len(times) - 1 and times[i + 1] - times[i] < REST:
            weight, i = weight * PAUSE, i + 2
        else:
            weight, i = weight * INSIDE, i + 1
    return weight


def _manual(mark) -> bool:
    return mark.auth_method == "manual"


def _roles(mark) -> tuple:
    """Cuánto parece una entrada y cuánto una salida. En una marcación manual lo dijo la persona que la registró."""
    if _manual(mark):
        return (1, .001) if mark.event_type == "entry" else (.001, 1)
    return ENTRY[mark.event_time.minute // 10], EXIT[mark.event_time.minute // 10]


@lru_cache(maxsize=8192)  # las mismas marcaciones se piden en cada pantalla
def _solve(times: tuple, roles: tuple, working: bool) -> list:
    """La mejor combinación: (primera, última o None, certeza). working: la última puede ser de alguien que sigue en turno."""
    n, options = len(times), []
    for i in range(n):
        entry, leave = roles[i]
        # Quien sigue en turno no ha olvidado nada: su salida todavía no llega
        alone = entry / 2 if working and i == n - 1 else 0
        found = [(i, False, alone + ALONE * (entry + leave) / 2)]
        for j in range(i + 1, n):
            length = times[j] - times[i]
            if length > MAX_SHIFT:
                break
            found.append((j, True, _length(length) * entry * roles[j][1] * _inside(times[i:j + 1])))

        if i and times[i] - times[i - 1] < REST:
            found = [(j, shift, weight * NO_REST) for j, shift, weight in found]
        options.append(found)

    # Hacia adelante, lo que suman todas las combinaciones y la mejor; hacia atrás, lo que suma el resto
    total, best, ahead = [1.0] + [0.0] * n, [(1.0, None)] + [(0.0, None)] * n, [0.0] * n + [1.0]
    for i in range(n):
        for j, shift, weight in options[i]:
            total[j + 1] += total[i] * weight
            best[j + 1] = max(best[j + 1], (best[i][0] * weight, (i, j, shift, weight)), key=lambda b: b[0])
    for i in reversed(range(n)):
        ahead[i] = sum(weight * ahead[j + 1] for j, _, weight in options[i])

    result, at = [], n
    while at:
        i, j, shift, weight = best[at][1]
        result.append((i, j if shift else None, total[i] * weight * ahead[j + 1] / total[n]))
        at = i
    return result[::-1]


def pair_marks(records: list, now: Optional[datetime] = None, confirmed: list = ()) -> list:
    """Los turnos de una persona, en orden. Cada uno: start y end (marcaciones, una puede faltar), minutes y state:
    «ok» tiene horas, «open» entró y sigue en turno, «review» le falta una marcación o no está claro.
    confirmed: turnos que alguien confirmó (id, start_time, end_time). Esos no se calculan: valen tal como se confirmaron."""
    known = {time for c in confirmed for time in (c.start_time, c.end_time)}
    # A la misma hora, la salida de un turno va antes que la entrada del siguiente
    marks = []
    for r in sorted(records, key=lambda r: (r.event_time, _manual(r) and r.event_type == "entry")):
        if not marks or _manual(r) or _manual(marks[-1]) or r.event_time - marks[-1].event_time >= SAME_MARK:
            marks.append(r)
        elif r.event_time in known and marks[-1].event_time not in known:
            marks[-1] = r  # después llegó otra casi igual: manda la que se confirmó

    at, fixed = {m.event_time: i for i, m in enumerate(marks)}, {}
    for c in confirmed:
        if at.get(c.start_time, len(marks)) < at.get(c.end_time, -1):  # si borraron una de las dos, ya no vale
            fixed[at[c.start_time]] = at[c.end_time], c.id
    chains, i, follows = [], 0, False
    while i < len(marks):
        if i in fixed:
            end, id = fixed[i]
            chains.append(SimpleNamespace(start=marks[i], end=marks[end], minutes=int((marks[end].event_time - marks[i].event_time).total_seconds() // 60), state="ok", confirmed=id))
            i, follows = end + 1, False
            continue
        if not follows or marks[i].event_time - marks[i - 1].event_time > MAX_SHIFT:
            chains.append([])
        chains[-1].append(marks[i])
        i, follows = i + 1, True

    shifts = []
    for chain in chains:
        if not isinstance(chain, list):
            shifts.append(chain)
            continue
        working = now is not None and chain is chains[-1] and now - chain[-1].event_time <= MAX_SHIFT
        for i, j, sure in _solve(tuple(m.event_time for m in chain), tuple(map(_roles, chain)), working):
            first = chain[i]
            if j is not None:
                length = chain[j].event_time - first.event_time
                ok = sure >= SURE and length >= timedelta(hours=1)
                shifts.append(SimpleNamespace(start=first, end=chain[j], minutes=int(length.total_seconds() // 60) if ok else None, state="ok" if ok else "review", confirmed=None))
            elif working and i == len(chain) - 1 and not (_manual(first) and first.event_type == "exit"):
                shifts.append(SimpleNamespace(start=first, end=None, minutes=None, state="open", confirmed=None))
            else:
                entry, leave = _roles(first)
                leaving = leave > 2 * entry and (_manual(first) or not 9 <= first.event_time.hour < 12)  # a media mañana nadie termina turno
                shifts.append(SimpleNamespace(**{"start": None, "end": first} if leaving else {"start": first, "end": None}, minutes=None, state="review", confirmed=None))
    return shifts


def complete(times: List[datetime], first: datetime, last: datetime, low: datetime, high: datetime) -> bool:
    """Si con lo leído entre low y high ya se ven enteras las marcaciones seguidas que tocan el período de first a last."""
    inside = [t for t in times if first <= t < last]
    if not inside:
        return True
    sides = [low, *(t for t in times if t < first), inside[0]], [inside[-1], *(t for t in times if t >= last), high]
    return all(any(b - a > MAX_SHIFT for a, b in zip(side, side[1:])) for side in sides)


def reference(shift, references: list) -> tuple:
    """Turno de referencia que más se parece (o None) y minutos después de su hora de entrada. Solo es informativo."""
    if shift.state != "ok":
        return None, 0

    def distance(ref):
        start = datetime.combine(shift.start.event_time.date(), ref.start)
        # También si llegó antes de medianoche a un turno que empieza después, o al revés
        start = min((start + timedelta(days=d) for d in (-1, 0, 1)), key=lambda s: abs(s - shift.start.event_time))
        end = start + timedelta(minutes=ref.minutes)
        return abs(start - shift.start.event_time), abs(end - shift.end.event_time), start

    near = [(a + b, ref.name, start) for ref in references for a, b, start in [distance(ref)] if max(a, b) <= timedelta(hours=2)]
    if not near:
        return None, 0
    _, name, start = min(near)
    return name, max(int((shift.start.event_time - start).total_seconds() // 60), 0)
