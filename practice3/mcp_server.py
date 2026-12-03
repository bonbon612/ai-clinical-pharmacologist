"""Local MCP server for the reference chat. The calculation comes from work 2."""
import sys
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from clinical_mcp.calculators import calculate_egfr_2021

server = MCPServer("ckd-medication-reference")


@server.tool(structured_output=True)
def calculate_egfr(
    age: Annotated[int, Field(ge=18, le=120)],
    sex: Literal["female", "male"],
    creatinine: Annotated[float, Field(ge=0.2, le=20)],
) -> dict[str, object]:
    """Calculate eGFR from fictitious values using CKD-EPI 2021."""
    value = calculate_egfr_2021(creatinine, age, sex)["value"]
    return {"value": value, "unit": "мл/мин/1,73 м²", "code": "CKD_EPI_2021"}


# Keep the server's published argument models as strict as the harness registry.
for tool in server._tool_manager._tools.values():
    model = tool.fn_metadata.arg_model
    model.model_config["extra"] = "forbid"
    model.model_rebuild(force=True)
    tool.parameters = model.model_json_schema()


if __name__ == "__main__":
    server.run(transport="stdio")
