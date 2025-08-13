# -*- coding: utf-8 -*-
import json
import xml.etree.ElementTree as ET
from typing import Optional, Dict, List, Tuple

# ============
#  Modelos
# ============
class PlayerItems(object):
    # Para player_items y player_depotitems
    def __init__(self, data: dict):
        self.player_id = data.get("player_id")
        self.pid = data.get("pid")
        self.sid = data.get("sid")
        self.itemtype = data.get("itemtype")
        self.count = data.get("count")
        raw_attr = data.get("attributes")
        # Normaliza atributos:
        # None / "" / "0x" => None (INSERT pondrá NULL)
        # "0x..." => se deja tal cual SIN comillas
        if not raw_attr or raw_attr == "0x":
            self.attributes = "''"
        else:
            self.attributes = raw_attr

    def __str__(self):
        return f"PlayerID: {self.player_id} ItemType: {self.itemtype} Count: {self.count} Attr: {self.attributes}"



class Item(object):
    def __init__(self, data: dict):
        self.id = data.get("id")
        self.name = data.get("name")

    def __str__(self):
        return f"ID: {self.id} name: {self.name}"


# ============
#  Helpers
# ============
def LoadXmls(path: str) -> Dict[str, Item]:
    dict_item: Dict[str, Item] = {}
    tree = ET.parse(path)
    rootTfs = tree.getroot()
    for child in rootTfs:
        dict_item[child.attrib.get("id")] = Item(child.attrib)
    return dict_item

def LoadJson(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as content:
        return json.load(content)

def sql_escape(s: Optional[str]) -> str:
    if s is None:
        return ""
    return s.replace("'", "''")

def fmt_attr(attr: Optional[str]) -> str:
    """
    Devuelve representación SQL para 'attributes':
    - NULL si no hay atributos
    - 0x... (sin comillas) si viene en hex
    - '' -> NULL
    """
    # if isinstance(attr, str) and attr.startswith("0x"):
    #     return attr
    return "''"

# Tu mapeo de items
map_items_tfs = LoadXmls("itemsTFS.xml")
map_items_canary = LoadXmls("itemsCanary.xml")

# Carga fuentes
ainhoData = LoadJson("ainho.json")
helper = LoadJson("helper.json")  # mapa manual opcional old_id->new_id

player_items_block = next(filter(lambda x: x.get("name") == "player_items", ainhoData))
player_depotitems_block = next(filter(lambda x: x.get("name") == "player_depotitems", ainhoData))
player_outfits_block = next(filter(lambda x: x.get("name") == "player_outfits", ainhoData), None)  # opcional

data_account = next(filter(lambda x: x.get("name") == "accounts", ainhoData))
data_players = next(filter(lambda x: x.get("name") == "players", ainhoData))


# ============
#  Mapeo de itemIDs por nombre + helper.json
# ============
def find_canary_item_id_from_tfs_id(tfs_id: str) -> Optional[str]:
    """
    Busca el ID de Canary equivalente al de TFS:
    1) helper.json (override manual)
    2) por nombre del items.xml
    """
    # 1) helper.json directo
    manual = helper.get(tfs_id)
    if manual is not None:
        return str(manual)

    # 2) por nombre
    item_tfs = map_items_tfs.get(tfs_id)
    if item_tfs is None:
        return None

    # Busca coincidencias por nombre en Canary
    matches = [it for it in map_items_canary.values() if it.name == item_tfs.name]
    if not matches:
        return None

    # Si hay varios, elegimos el último (o el primero) o alguna heurística:
    # Aquí se puede meter lógica por nombre (e.g. "ring", "backpack", etc.)
    # Ejemplo básico: si hay varios y es "ring", elige el último
    if len(matches) > 1 and "ring" in (item_tfs.name or "").lower():
        return matches[-1].id
    # En caso general toma el último
    return matches[-1].id


# ============
#  Formateadores de filas
# ============
def formater_tuple(player_id, pid, sid, idItem, count, attr) -> Tuple[int, int, int, str, int, Optional[str]]:
    """
    Estructura cruda de fila: para player_items el orden final es (player_id, pid, sid, itemtype, count, attributes)
    Para player_depotitems el orden final será (player_id, sid, pid, itemtype, count, attributes)
    """
    # ejemplo especial heredado:
    # si es 2854 fuerza atributo hex
    # if str(idItem) == "2854":
    #     attr = '0x26000000802c00000080'
    return (player_id, pid, sid, str(idItem), count, attr)

def stringify_player_items_row(t: Tuple[int, int, int, str, int, Optional[str]]) -> str:
    # (player_id, pid, sid, itemtype, count, attributes)
    playerId, pid, sid, idItem, count, attr = t
    return f"({playerId}, {pid}, {sid}, {idItem}, {count}, {fmt_attr(attr)})"

def stringify_player_depotitems_row(t: Tuple[int, int, int, str, int, Optional[str]]) -> str:
    # Cambiar a (player_id, sid, pid, itemtype, count, attributes)
    playerId, pid, sid, idItem, count, attr = t
    pidTarget = int(pid)
    pidTarget += 1
    pid = str(pidTarget)
    return f"({playerId}, {sid}, {pid}, {idItem}, {count}, {fmt_attr(attr)})"


# ============
#  Construcción de contenidos
# ============
def build_tuples(itear: dict) -> List[Tuple[int, int, int, str, int, Optional[str]]]:
    """
    Recorre un bloque (player_items o player_depotitems) y devuelve tuplas formateadas
    con IDs ya remapeados a Canary si es posible.
    """
    result = []
    for dat in itear.get("data", []):
        pitem = PlayerItems(dat)
        # Remapeo de itemtype
        new_id = find_canary_item_id_from_tfs_id(str(pitem.itemtype))
        if new_id is None:
            # Log mínimo en stdout
            print("Alerta: item no encontrado en Canary:", pitem.itemtype, map_items_tfs.get(str(pitem.itemtype)).name if map_items_tfs.get(str(pitem.itemtype)) else None)
            # Si prefieres, puedes usar el ID original como fallback:
            new_id = str(pitem.itemtype)

        result.append(
            formater_tuple(
                pitem.player_id, pitem.pid, pitem.sid, new_id, pitem.count, pitem.attributes
            )
        )
    return result


# ============
#  Volcados SQL
# ============
def volcado_player_items(content_tuples: List[Tuple[int, int, int, str, int, Optional[str]]]) -> str:
    if not content_tuples:
        return ""
    return f"""
--
-- Volcado de datos para la tabla `player_items`
--
INSERT INTO `player_items` (`player_id`, `pid`, `sid`, `itemtype`, `count`, `attributes`) VALUES
{",\n".join(stringify_player_items_row(t) for t in content_tuples)};
"""

def volcado_player_depotitems(content_tuples: List[Tuple[int, int, int, str, int, Optional[str]]]) -> str:
    if not content_tuples:
        return ""
    return f"""
--
-- Volcado de datos para la tabla `player_depotitems`
--
INSERT INTO `player_depotitems` (`player_id`, `sid`, `pid`, `itemtype`, `count`, `attributes`) VALUES
{",\n".join(stringify_player_depotitems_row(t) for t in content_tuples)};
"""


def volcado_account(content: List[dict]) -> str:
    if not content:
        return ""
    def normalize(obj: dict) -> str:
        # Escapa strings
        name = sql_escape(obj.get('name'))
        email = sql_escape(obj.get('email'))
        password = sql_escape(obj.get('password'))
        acc_type = obj.get('type')  # int
        # Si tu schema de accounts tiene más columnas, ajusta aquí
        return f"({obj.get('id')}, '{name}', '{email}', '{password}', {acc_type}, 10000)"
    return f"""
--
-- Volcado de datos para la tabla `accounts`
--
INSERT INTO `accounts`
(`id`, `name`, `email`, `password`, `type`, `coins_transferable`) VALUES
{",\n".join(normalize(obj) for obj in content)};
"""

def volcado_players(content: List[dict]) -> str:
    if not content:
        return ""
    def normalize(obj: dict) -> str:
        # Town por vocación (tu regla original)
        town = 8
        if obj.get("vocation") == "0":
            town = 3
        name = sql_escape(obj.get('name'))
        return (
            f"({obj.get('id')}, '{name}', {obj.get('group_id')}, {obj.get('account_id')}, "
            f"{obj.get('level')}, {obj.get('vocation')}, {obj.get('health')}, {obj.get('healthmax')}, "
            f"{obj.get('experience')}, {obj.get('lookbody')}, {obj.get('lookfeet')}, {obj.get('lookhead')}, "
            f"{obj.get('looklegs')}, {obj.get('looktype')}, {obj.get('maglevel')}, {obj.get('mana')}, "
            f"{obj.get('manamax')}, {obj.get('manaspent')}, {town}, '', {obj.get('cap')}, {obj.get('sex')}, "
            f"{obj.get('skill_club')}, {obj.get('skill_club_tries')}, {obj.get('skill_sword')}, "
            f"{obj.get('skill_sword_tries')}, {obj.get('skill_axe')}, {obj.get('skill_axe_tries')}, "
            f"{obj.get('skill_dist')}, {obj.get('skill_dist_tries')})"
        )
    return f"""
--
-- Volcado de datos para la tabla `players`
--
INSERT INTO `players`
(`id`, `name`, `group_id`, `account_id`, `level`, `vocation`, `health`, `healthmax`, `experience`,
 `lookbody`, `lookfeet`, `lookhead`, `looklegs`, `looktype`, `maglevel`, `mana`, `manamax`, `manaspent`,
 `town_id`, `conditions`, `cap`, `sex`, `skill_club`, `skill_club_tries`, `skill_sword`, `skill_sword_tries`,
 `skill_axe`, `skill_axe_tries`, `skill_dist`, `skill_dist_tries`) VALUES
{",\n".join(normalize(obj) for obj in content)};
"""

# ============
#  Construir todo
# ============
tuples_items = build_tuples(player_items_block)
tuples_depot = build_tuples(player_depotitems_block)

result_account = volcado_account(data_account.get("data", []))
result_players = volcado_players(data_players.get("data", []))
result_items = volcado_player_items(tuples_items)
result_depot = volcado_player_depotitems(tuples_depot)

result_sql = result_account + result_players + result_items + result_depot

with open("result.sql", "w", encoding="utf-8") as f:
    f.write(result_sql)

print("Generado result.sql")
