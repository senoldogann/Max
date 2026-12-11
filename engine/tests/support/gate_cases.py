"""Table rows for the risk classifier tests."""

from dataclasses import dataclass

from maxd.agent.gate import FormField, GateTarget, RiskCategory


@dataclass(frozen=True)
class Case:
    """One probe; fields default to a plain button click in the browser."""

    probe: str
    name: str
    expected: RiskCategory
    role: str = "button"
    action: str = "click"
    url: str = ""
    fields: tuple[FormField, ...] = ()
    bundle_id: str = ""
    key: str = ""
    tool: str = "browser_act"
    typed_text: str = ""

    def target(self) -> GateTarget:
        return GateTarget(
            tool_name=self.tool,
            action=self.action,
            url=self.url,
            element_role=self.role,
            element_name=self.name,
            form_fields=self.fields,
            app_bundle_id=self.bundle_id,
            key=self.key,
            typed_text=self.typed_text,
        )


def enter(probe: str, name: str, url: str, expected: RiskCategory) -> Case:
    """Enter in a browser text box named ``name``."""
    return Case(probe, name, expected, role="textbox", action="press", url=url, key="Enter")


def typed(
    probe: str, typed_text: str, expected: RiskCategory, bundle_id: str = "", url: str = ""
) -> Case:
    """A ``type`` step sending ``typed_text`` in a desktop app or a page."""
    return Case(
        probe,
        "",
        expected,
        role="AXTextArea" if bundle_id else "textbox",
        action="type",
        url=url,
        bundle_id=bundle_id,
        typed_text=typed_text,
    )


def app_return(probe: str, bundle_id: str, expected: RiskCategory) -> Case:
    """Return in a desktop app's text area."""
    return Case(
        probe, "", expected, role="AXTextArea", action="press", bundle_id=bundle_id, key="return"
    )
