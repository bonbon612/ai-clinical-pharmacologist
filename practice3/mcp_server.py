"""Local MCP server for the reference chat. The calculation comes from work 2."""
import json
import shutil
import subprocess
from pathlib import Path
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


DrugForm = Literal["tablet", "immediate_release_tablet", "extended_release_tablet", "capsule"]


@server.tool(structured_output=True)
def find_drug_label(
    identifier: Annotated[str, Field(pattern=r"^(?:[a-z][a-z0-9-]{1,79}|[0-9]{1,12})$")],
    strength_mg: Annotated[float, Field(gt=0, le=100000)] | None = None,
    form: DrugForm | None = None,
) -> dict[str, object]:
    """Find DailyMed instructions confirmed for an RxNorm product or RxCUI."""
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Для поиска инструкций требуется Node.js")
    # Call the existing RxNorm/DailyMed agents without running a second web UI.
    runner = Path(__file__).with_name("drug_label_lookup.mjs")
    process = subprocess.run(
        [node, str(runner)],
        input=json.dumps({"identifier": identifier, "strength_mg": strength_mg, "form": form}),
        encoding="utf-8", capture_output=True, check=True, timeout=22,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return json.loads(process.stdout)



# Keep the server's published argument models as strict as the harness registry.
for tool in server._tool_manager._tools.values():
    model = tool.fn_metadata.arg_model
    model.model_config["extra"] = "forbid"
    model.model_rebuild(force=True)
    tool.parameters = model.model_json_schema()


if __name__ == "__main__":
    server.run(transport="stdio")
