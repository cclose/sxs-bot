"""Fixed class roles and the known Sword x Staff class mappings."""

CLASS_ROLES = ('Healer', 'Fighter', 'Tank', 'Mage')
KNOWN_CLASS_ROLES = {
    'Sage': 'Healer', 'Dominator': 'Healer', 'Arcanist': 'Healer',
    'Destroyer': 'Mage', 'Sorceror': 'Mage',
    'Duelist': 'Fighter', 'Conqueror': 'Fighter',
    'Guardian': 'Tank', 'Paladin': 'Tank', 'Knight': 'Tank',
}


def class_role(value):
    return next((role for role in CLASS_ROLES if role.casefold() == (value or '').strip().casefold()), None)
