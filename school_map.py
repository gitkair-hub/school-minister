"""Учебные и общие помещения НИШ Уральска по фотографиям этажей."""
from math import sqrt
from typing import NamedTuple

from floor_map import Room, room


class Corridor(NamedTuple):
    path: str
    width: int


class FloorPlan(NamedTuple):
    frame: str
    rooms: dict[str, Room]
    blocks: tuple[str, ...]
    corridors: tuple[Corridor, ...]
    corridor_label: tuple[int, int, int]
    open_area: str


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


def plan(frame, rooms, *, blocks, corridors, corridor_label, open_area=""):
    return FloorPlan(frame, dict(sorted(rooms.items())), blocks, corridors, corridor_label, open_area)


# На первых двух этажах диагональные крылья окружают открытый двор.
# На третьем этаже учебный блок повёрнут: его продольный коридор идёт горизонтально.
SCHOOL_FLOOR_PLANS = {
    1: plan("0 0 1200 875", {
        "119": Room("M101 273L211 176L306 271L191 382Z", 203, 279, "Столовая", "Столовая"),
        **diagonal_rooms((232, 325), 22, 55, [
            ("118", 76, 52, "NIS Engineering", "Инжен."),
            ("117", 128, 68, "NIS Engineering", "Инжен."),
        ]),
        **diagonal_rooms((437, 89), -78, 56, [
            ("125", -8, 64, *CHEMISTRY),
            ("126", 56, 74, *CHEMISTRY),
            ("127", 130, 70, *CHEMISTRY),
            ("128", 225, 88, *CHEMISTRY),
            ("130", 393, 104, "География", "География"),
            ("131", 497, 97, *RUSSIAN),
            ("132", 600, 82, "Нанотехнологии", "Нано"),
        ]),
        **diagonal_rooms((437, 89), 22, 54, [
            ("124", 0, 91, *CHEMISTRY),
        ]),
        **diagonal_rooms((324, 520), -83, 59, [
            ("121", 155, 84, "Экономика", "Экономика"),
        ], slope=-1),
        "113": room(24, 623, 296, 825, "Спортзал", "Спортзал"),
        "133": room(979, 565, 1114, 681, "Библиотека", "Библиотека"),
        "134": room(963, 687, 1181, 836, "Актовый зал", "Актовый зал"),
        "135": room(820, 728, 915, 836, "Искусство", "Искусство"),
        "136": room(820, 603, 915, 646, "Искусство", "Искусство"),
        "136/1": room(820, 646, 915, 701, "Гончарная", "Гончарная"),
    }, blocks=(
        "M123 98L401 376L401 449L325 526L28 216Z",
        "M487 18L1001 533L878 656L364 142Z",
        "M433 283L490 340L475 379L510 385H651L735 404L704 465H505L453 413L415 402L365 352Z",
        "M18 617H330V831H18Z",
        "M814 597H917L943 560H1120V681H1187V842H814Z",
    ), corridors=(
        Corridor("M437 89L939 591V836", 44),
        Corridor("M242 335L376 469L324 521L473 371L511 409H733L751 403", 44),
        Corridor("M324 520V721H296", 44),
        Corridor("M939 627H979", 40),
    ), corridor_label=(623, 409, 0), open_area="M600 555L714 671L600 787L486 671Z"),
    2: plan("0 0 1200 890", {
        **diagonal_rooms((105, 253), -109, 85, [
            ("236", 0, 75, *PHYSICS),
            ("237", 75, 75, *PHYSICS),
            ("238", 150, 75, *PHYSICS),
            ("239", 225, 82, *MATH),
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
        **diagonal_rooms((366, 674), 24, 80, [
            ("232", 0, 76, *KAZAKH),
            ("231", 76, 76, *KAZAKH),
            ("230", 152, 76, *KAZAKH),
        ], slope=-1),
        **diagonal_rooms((366, 674), -101, 77, [
            ("240", 206, 80, *MATH),
        ], slope=-1),
        "214": room(399, 796, 506, 864, "Казахский язык", "Казахский"),
        "210": room(808, 796, 924, 864, *RUSSIAN),
        "209": room(924, 796, 1039, 864, *RUSSIAN),
        "208": room(1039, 796, 1168, 864, *ENGLISH),
        "204": room(1078, 598, 1168, 658, *ENGLISH),
        "205": room(1078, 658, 1168, 718, *ENGLISH),
        "206": room(1078, 718, 1168, 788, *ENGLISH),
        "224": room(947, 651, 1030, 698, *ENGLISH),
        "223": room(947, 698, 1030, 744, *ENGLISH),
    }, blocks=(
        "M181 166L469 455L307 617L18 329Z",
        "M516 24L1048 555L877 726L348 193Z",
        "M342 658L512 489L609 586L440 756Z",
        "M393 767H941V620L989 592H1174V870H393Z",
    ), corridors=(
        Corridor("M105 253L391 539V576L430 610", 48),
        Corridor("M440 112L970 642L1006 606H1054V770", 48),
        Corridor("M684 356L320 720V770H1054", 48),
        Corridor("M655 327L624 358V770", 42),
    ), corridor_label=(724, 770, 0)),
    3: plan("0 0 940 350", {
        **{str(number): room(24 + index * 178, 24, 24 + (index + 1) * 178, 139, *MATH)
           for index, number in enumerate(range(301, 306))},
        "307": room(24, 217, 378, 326, *MATH),
        "306": room(504, 217, 804, 326, *MATH),
    }, blocks=("M18 18H922V223H810V332H18Z",),
       corridors=(Corridor("M22 178H920", 78),), corridor_label=(470, 178, 0)),
}

SCHOOL_ROOM_FLOORS = {
    number: floor
    for floor, floor_plan in SCHOOL_FLOOR_PLANS.items()
    for number in floor_plan.rooms
}
