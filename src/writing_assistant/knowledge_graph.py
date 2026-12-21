"""轻量级故事知识图谱。

维护人物、地点、事件、世界规则及关系三元组，为符号逻辑校验提供结构化基础。
"""

from typing import Any, Dict, List, Optional

from .models import Character, Event, Location, Setting, WorldRule


class StoryKnowledgeGraph:
    """用于故事一致性校验的知识图谱。"""

    def __init__(self):
        self.characters: Dict[str, Character] = {}
        self.locations: Dict[str, Location] = {}
        self.events: List[Event] = []
        self.rules: List[WorldRule] = []

    def add_character(self, character: Character) -> None:
        """添加人物；同名人物合并列表字段（保序去重），status/species 非默认覆盖。

        入库一律深拷贝，避免原地修改污染外部 Setting/Character 对象。
        """
        name = character.name
        if name in self.characters:
            existing = self.characters[name]
            existing.aliases = list(dict.fromkeys(existing.aliases + character.aliases))
            existing.abilities = list(dict.fromkeys(existing.abilities + character.abilities))
            existing.goals = list(dict.fromkeys(existing.goals + character.goals))
            existing.affiliations = list(dict.fromkeys(existing.affiliations + character.affiliations))
            if character.description:
                existing.description = character.description
            if character.status != "存活":
                existing.status = character.status
            if character.species and character.species != "人类":
                existing.species = character.species
        else:
            self.characters[name] = character.model_copy(deep=True)

    def add_location(self, location: Location) -> None:
        """添加地点；同名地点会合并属性（保序去重）。"""
        name = location.name
        if name in self.locations:
            existing = self.locations[name]
            existing.properties = list(dict.fromkeys(existing.properties + location.properties))
            if location.description:
                existing.description = location.description
        else:
            self.locations[name] = location.model_copy(deep=True)

    def add_event(self, event: Event) -> None:
        """添加事件。"""
        self.events.append(event)

    def add_rule(self, rule: WorldRule) -> None:
        """添加世界规则；相同描述的规则不重复添加。"""
        if not any(r.description == rule.description for r in self.rules):
            self.rules.append(rule)

    def get_character(self, name: str) -> Optional[Character]:
        """根据名称或别名查找人物。"""
        if name in self.characters:
            return self.characters[name]
        for char in self.characters.values():
            if name in char.aliases:
                return char
        return None

    def get_location(self, name: str) -> Optional[Location]:
        return self.locations.get(name)

    def merge(self, other: "StoryKnowledgeGraph") -> "StoryKnowledgeGraph":
        """将另一个知识图谱合并到当前图谱中。"""
        for char in other.characters.values():
            self.add_character(char)
        for loc in other.locations.values():
            self.add_location(loc)
        for event in other.events:
            self.add_event(event)
        for rule in other.rules:
            self.add_rule(rule)
        return self

    @classmethod
    def from_setting(cls, setting: Setting) -> "StoryKnowledgeGraph":
        """从 Setting 对象构建知识图谱。"""
        kg = cls()
        kg.rules = list(setting.world_rules)
        for char in setting.characters:
            kg.add_character(char)
        for loc in setting.locations:
            kg.add_location(loc)
        return kg

    def to_dict(self) -> Dict[str, Any]:
        """序列化为字典，便于调试与展示。"""
        return {
            "characters": {k: v.model_dump() for k, v in self.characters.items()},
            "locations": {k: v.model_dump() for k, v in self.locations.items()},
            "events": [e.model_dump() for e in self.events],
            "rules": [r.model_dump() for r in self.rules],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "StoryKnowledgeGraph":
        """从 to_dict 的字典恢复图谱（用于世界线克隆）。"""
        kg = cls()
        kg.characters = {k: Character(**v) for k, v in data.get("characters", {}).items()}
        kg.locations = {k: Location(**v) for k, v in data.get("locations", {}).items()}
        kg.events = [Event(**e) for e in data.get("events", [])]
        kg.rules = [WorldRule(**r) for r in data.get("rules", [])]
        return kg

    def clone(self) -> "StoryKnowledgeGraph":
        """深拷贝当前图谱，供推演世界线分支使用。"""
        return self.from_dict(self.to_dict())
