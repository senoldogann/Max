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
        )


def enter(probe: str, name: str, url: str, expected: RiskCategory) -> Case:
    """Enter in a browser text box named ``name``."""
    return Case(probe, name, expected, role="textbox", action="press", url=url, key="Enter")


def app_return(probe: str, bundle_id: str, expected: RiskCategory) -> Case:
    """Return in a desktop app's text area."""
    return Case(
        probe, "", expected, role="AXTextArea", action="press", bundle_id=bundle_id, key="return"
    )
