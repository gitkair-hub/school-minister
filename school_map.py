"""Учебные и общие помещения НИШ Уральска по фотографиям этажей."""
from math import sqrt
from typing import NamedTuple

from floor_map import Room, room


class FloorPlan(NamedTuple):
    frame: str
    rooms: dict[str, Room]
    blocks: tuple[str, ...]


def diagonal_rooms(origin, offset, depth, positions, *, slope=1):
    """Ряд помещений вдоль диагонального крыла. Подписи остаются горизонтальными."""
    origin_x, origin_y = origin
    unit = sqrt(0.5)

    def point(along, across):
        return origin_x + (along - slope * across) * unit, origin_y + (slope * along + across) * unit

    rooms = {}
    for number, start, width, name, label in positions:
        end = start + width
        far_edge = offset + depth
        corners = (point(start, offset), point(end, offset),
                   point(end, far_edge), point(start, far_edge))
        outline = "M" + "L".join(f"{x:.1f} {y:.1f}" for x, y in corners) + "Z"
        x, y = point(start + width / 2, offset + depth / 2)
        rooms[number] = Room(outline, x, y, name, label)
    return rooms


CHEMISTRY = ("Химия", "Химия")
KAZAKH = ("Казахский язык и литература", "Казахский")
RUSSIAN = ("Русский язык и литература", "Русский")
ENGLISH = ("Английский язык", "Английский")
COMPUTING = ("Информатика", "Информ.")
PHYSICS = ("Физика", "Физика")
BIOLOGY = ("Биология", "Биология")
MATH = ("Математика", "Математика")


def plan(frame, rooms, *blocks):
    return FloorPlan(frame, dict(sorted(rooms.items())), blocks)


# Диагональные крылья и группы помещений показаны в той же ориентации,
# что на фотографиях первого и второго этажей. Между группами оставлены поля.
SCHOOL_FLOOR_PLANS = {
    1: plan("0 0 1200 820", {
        **diagonal_rooms((110, 258), -108, 166, [
            ("119", 36, 162, "Столовая", "Столовая"),
        ]),
        **diagonal_rooms((110, 258), 24, 92, [
            ("118", 207, 64, "NIS Engineering", "Engineering"),
            ("117", 271, 86, "NIS Engineering", "Engineering"),
        ]),
        **diagonal_rooms((442, 122), -113, 89, [
            ("125", 0, 77, *CHEMISTRY),
            ("126", 77, 76, *CHEMISTRY),
            ("127", 153, 77, *CHEMISTRY),
            ("128", 230, 82, *CHEMISTRY),
            ("130", 363, 83, "География", "География"),
            ("131", 446, 82, *RUSSIAN),
            ("132", 556, 94, "Нанотехнологии", "Нано"),
        ]),
        **diagonal_rooms((442, 122), 24, 95, [
            ("124", 0, 109, *CHEMISTRY),
            ("121", 240, 90, "Экономика", "Экономика"),
        ]),
        "113": room(25, 618, 274, 756, "Спортзал", "Спортзал"),
        "133": room(956, 579, 1168, 674, "Библиотека", "Библиотека"),
        "134": room(956, 674, 1168, 792, "Актовый зал", "Актовый зал"),
        "135": room(838, 704, 928, 792, "Искусство", "Искусство"),
        "136": room(838, 574, 928, 640, "Искусство", "Искусство"),
        "136/1": room(838, 640, 928, 704, "Гончарная", "Гончарная"),
    }, "M208 194L453 438L284 607L39 362Z", "M528 36L987 495L813 670L353 211Z",
       "M19 612H280V762H19Z", "M832 568H936V573H1174V798H832Z"),
    2: plan("0 0 1200 890", {
        **diagonal_rooms((105, 253), -109, 85, [
            ("236", 0, 75, *PHYSICS),
            ("237", 75, 75, *PHYSICS),
            ("238", 150, 75, *PHYSICS),
            ("239", 225, 82, *MATH),
            ("240", 307, 87, *MATH),
        ]),
        **diagonal_rooms((105, 253), 24, 84, [
            ("235", 67, 83, *PHYSICS),
            ("234", 150, 83, *PHYSICS),
            ("233", 250, 81, *ENGLISH),
        ]),
        **diagonal_rooms((440, 112), -110, 86, [
            ("244", 0, 72, *BIOLOGY),
            ("245", 72, 72, *BIOLOGY),
            ("246", 144, 72, *BIOLOGY),
            ("247", 216, 72, *BIOLOGY),
            ("248", 288, 82, *KAZAKH),
            ("200", 422, 80, "История Казахстана", "История РК"),
            ("201", 502, 76, *COMPUTING),
            ("202", 578, 76, *COMPUTING),
            ("203", 654, 76, *COMPUTING),
        ]),
        **diagonal_rooms((440, 112), 24, 91, [
            ("243", 0, 89, *BIOLOGY),
            ("241", 188, 80, *COMPUTING),
            ("228", 412, 80, "Всемирная история", "История"),
            ("227", 492, 80, *COMPUTING),
            ("226", 572, 80, *RUSSIAN),
            ("225", 652, 82, "Кабинет для групповой работы", "Групповая"),
        ]),
        **diagonal_rooms((320, 720), -45, 90, [
            ("232", 0, 76, *KAZAKH),
            ("231", 76, 76, *KAZAKH),
            ("230", 152, 76, *KAZAKH),
        ], slope=-1),
        "214": room(399, 796, 506, 864, "Казахский язык", "Казахский"),
        "210": room(808, 796, 924, 864, *RUSSIAN),
        "209": room(924, 796, 1039, 864, *RUSSIAN),
        "208": room(1039, 796, 1168, 864, *ENGLISH),
        "204": room(1039, 602, 1168, 666, *ENGLISH),
        "205": room(1039, 666, 1168, 728, *ENGLISH),
        "206": room(1039, 728, 1168, 788, *ENGLISH),
        "224": room(947, 671, 1029, 728, *ENGLISH),
        "223": room(947, 728, 1029, 788, *ENGLISH),
    }, "M181 166L469 455L307 617L18 329Z", "M516 24L1048 555L877 726L348 193Z",
       "M280 694L480 494L543 557L343 757Z", "M393 790H811V791H941V665H1033V596H1174V870H393Z"),
    3: plan("0 0 940 350", {
        **{str(number): room(24 + index * 178, 24, 24 + (index + 1) * 178, 139, *MATH)
           for index, number in enumerate(range(301, 306))},
        "307": room(24, 217, 378, 326, *MATH),
        "306": room(504, 217, 804, 326, *MATH),
    }, "M18 18H922V223H810V332H18Z"),
}
