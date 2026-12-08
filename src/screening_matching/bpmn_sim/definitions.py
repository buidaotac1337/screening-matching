"""Đọc file ``.bpmn20.xml`` thành định nghĩa process cho engine tối giản (SPEC §4H).

Chỉ hỗ trợ tập con cần dùng: start (none/message/timer), end, external worker task, user task,
boundary error gắn vào external worker task, sequence flow tuyến tính.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import timedelta
from importlib.resources import files
from typing import Final

BPMN_NS: Final = "http://www.omg.org/spec/BPMN/20100524/MODEL"
FLOWABLE_NS: Final = "http://flowable.org/bpmn"
PACKAGE: Final = "screening_matching.bpmn_sim"
SUFFIX: Final = ".bpmn20.xml"
_DURATION: Final = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)
_EXPRESSION: Final = re.compile(r"^\$\{(?P<name>[A-Za-z_]\w*)\}$")
SUPPORTED: Final = frozenset(
    {"startEvent", "endEvent", "serviceTask", "userTask", "boundaryEvent", "sequenceFlow"}
)


class DefinitionError(ValueError):
    """File BPMN dùng phần tử ngoài tập con được hỗ trợ hoặc sai cấu trúc."""


@dataclass(frozen=True, slots=True)
class Node:
    """Một nút của process.

    Attributes:
        id: Id trong XML.
        kind: ``start``, ``end``, ``external``, ``user`` hoặc ``boundary_error``.
        name: Tên hiển thị.
        topic: Topic External Worker (có thể là biểu thức ``${bien}``).
        attached_to: Nút mà boundary error gắn vào.
        error_code: Mã lỗi boundary bắt.
    """

    id: str
    kind: str
    name: str
    topic: str | None = None
    attached_to: str | None = None
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class ProcessDef:
    """Định nghĩa một process.

    Attributes:
        key: Id process (``processDefinitionKey`` của Flowable).
        name: Tên hiển thị.
        xml: Nội dung XML gốc (UI vẽ bằng bpmn-js).
        nodes: Nút theo id.
        outgoing: Nút → nút kế tiếp (tuyến tính).
        start: Id nút start.
        timer_cycle: Chu kỳ timer start, ``None`` nếu không phải timer.
        boundaries: Nút external → boundary error gắn vào nó.
    """

    key: str
    name: str
    xml: str
    nodes: dict[str, Node]
    outgoing: dict[str, str]
    start: str
    timer_cycle: timedelta | None = None
    boundaries: dict[str, str] = field(default_factory=dict)

    def topic_for(self, node_id: str, variables: dict[str, object]) -> str:
        """Topic của external task, thay biểu thức ``${bien}`` bằng biến process.

        Args:
            node_id: Nút external task.
            variables: Biến process.

        Returns:
            Topic.

        Raises:
            DefinitionError: Nếu biểu thức trỏ tới biến không có.
        """
        topic = self.nodes[node_id].topic or ""
        match = _EXPRESSION.match(topic)
        if match is None:
            return topic
        value = variables.get(match["name"])
        if not isinstance(value, str):
            msg = f"{self.key}.{node_id}: thiếu biến chuỗi '{match['name']}' cho topic"
            raise DefinitionError(msg)
        return value


def parse_duration(text: str) -> timedelta:
    """ISO 8601 duration dạng ``P1D``, ``PT24H``, ``PT30M`` (đủ cho timer của PoC).

    Args:
        text: Chuỗi duration.

    Returns:
        Khoảng thời gian.

    Raises:
        DefinitionError: Nếu sai dạng.
    """
    match = _DURATION.match(text.strip())
    if match is None or not any(match.groupdict().values()):
        msg = f"duration không hỗ trợ: {text}"
        raise DefinitionError(msg)
    parts = {name: int(value or 0) for name, value in match.groupdict().items()}
    return timedelta(**parts)


def parse_process(xml: str) -> ProcessDef:
    """Dựng định nghĩa từ XML.

    Args:
        xml: Nội dung ``.bpmn20.xml``.

    Returns:
        Định nghĩa process.

    Raises:
        DefinitionError: Nếu có phần tử không hỗ trợ hoặc luồng không tuyến tính.
    """
    root = ET.fromstring(xml)  # noqa: S314 — file BPMN đi kèm package, không phải đầu vào ngoài
    errors = {el.get("id", ""): el.get("errorCode", "") for el in root.iter(f"{{{BPMN_NS}}}error")}
    process = root.find(f"{{{BPMN_NS}}}process")
    if process is None:
        msg = "không có phần tử <process>"
        raise DefinitionError(msg)
    nodes: dict[str, Node] = {}
    outgoing: dict[str, str] = {}
    timer: timedelta | None = None
    for element in process:
        tag = element.tag.removeprefix(f"{{{BPMN_NS}}}")
        if tag not in SUPPORTED:
            msg = f"phần tử không hỗ trợ: {tag}"
            raise DefinitionError(msg)
        if tag == "sequenceFlow":
            source = element.get("sourceRef", "")
            if source in outgoing:
                msg = f"nút {source} có nhiều hơn một luồng ra"
                raise DefinitionError(msg)
            outgoing[source] = element.get("targetRef", "")
            continue
        node, cycle = _node(element, tag, errors)
        timer = cycle or timer
        nodes[node.id] = node
    starts = [node.id for node in nodes.values() if node.kind == "start"]
    if len(starts) != 1:
        msg = "process phải có đúng một start event"
        raise DefinitionError(msg)
    boundaries = {
        node.attached_to: node.id
        for node in nodes.values()
        if node.kind == "boundary_error" and node.attached_to
    }
    return ProcessDef(
        key=process.get("id", ""),
        name=process.get("name", ""),
        xml=xml,
        nodes=nodes,
        outgoing=outgoing,
        start=starts[0],
        timer_cycle=timer,
        boundaries=boundaries,
    )


def _node(element: ET.Element, tag: str, errors: dict[str, str]) -> tuple[Node, timedelta | None]:
    """Một nút và chu kỳ timer (nếu là timer start)."""
    node_id, name = element.get("id", ""), element.get("name", "")
    if tag == "startEvent":
        cycle = element.find(f"{{{BPMN_NS}}}timerEventDefinition/{{{BPMN_NS}}}timeCycle")
        timer = None if cycle is None else parse_duration((cycle.text or "").split("/")[-1])
        return Node(node_id, "start", name), timer
    if tag == "endEvent":
        return Node(node_id, "end", name), None
    if tag == "userTask":
        return Node(node_id, "user", name), None
    if tag == "serviceTask":
        if element.get(f"{{{FLOWABLE_NS}}}type") != "external-worker":
            msg = f"{node_id}: chỉ hỗ trợ serviceTask flowable:type='external-worker'"
            raise DefinitionError(msg)
        return Node(node_id, "external", name, topic=element.get(f"{{{FLOWABLE_NS}}}topic")), None
    definition = element.find(f"{{{BPMN_NS}}}errorEventDefinition")
    if definition is None:
        msg = f"{node_id}: boundary event chỉ hỗ trợ loại error"
        raise DefinitionError(msg)
    code = errors.get(definition.get("errorRef", ""), "")
    attached = element.get("attachedToRef")
    return Node(node_id, "boundary_error", name, attached_to=attached, error_code=code), None


def load_processes() -> dict[str, ProcessDef]:
    """Đọc mọi process đi kèm package.

    Returns:
        Key process → định nghĩa.
    """
    folder = files(PACKAGE).joinpath("processes")
    out: dict[str, ProcessDef] = {}
    for entry in sorted(folder.iterdir(), key=lambda item: item.name):
        if entry.name.endswith(SUFFIX):
            definition = parse_process(entry.read_text(encoding="utf-8"))
            out[definition.key] = definition
    return out
