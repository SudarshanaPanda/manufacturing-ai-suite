#
# Apache v2 license
# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
#

import os
import sys
import time
import logging

import pytest

# Add parent directory to path for utils imports
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))
from utils import docker_utils
from utils import constants


# Import the fixture directly from conftest_docker.py
pytest_plugins = ["conftest_docker"]

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MULTIMODAL_VLLM_AGENTIC_TESTS", "false").lower() != "true",
    reason=(
        "Requires Intel Panther Lake or newer hardware and deployment devices; set "
        "RUN_MULTIMODAL_VLLM_AGENTIC_TESTS=true on a compatible runner"
    ),
)

logger = logging.getLogger(__name__)


@pytest.fixture(scope="module")
def multimodal_mcp_example_client(tmp_path_factory):
    """Virtualenv with the multimodal MCP example client requirements."""
    venv_python = docker_utils.setup_mcp_example_client(
        str(tmp_path_factory.mktemp("mcp_client") / ".venv"),
        app_dir=constants.MULTIMODAL_APPLICATION_DIRECTORY,
    )
    assert venv_python, "Failed to create the multimodal MCP example client virtualenv"
    return venv_python


def test_multimodal_make_up_vllm(setup_multimodal_environment):
    """TC_020: Testing 'make up_vllm' brings up all containers running and healthy"""
    logger.info("TC_020: Testing multimodal 'make up_vllm' deployment")

    base_containers = constants.get_app_config(constants.MULTIMODAL_SAMPLE_APP)["multimodal_container_list"]
    containers = base_containers + constants.MULTIMODAL_VLLM_EXTRA_CONTAINERS

    docker_utils._verify_stack_running_and_healthy("up_vllm", containers)


def test_multimodal_make_up_agentic(setup_multimodal_environment):
    """TC_021: Testing 'make up_agentic' brings up all containers running and healthy"""
    logger.info("TC_021: Testing multimodal 'make up_agentic' deployment")

    base_containers = constants.get_app_config(constants.MULTIMODAL_SAMPLE_APP)["multimodal_container_list"]
    containers = (
        base_containers
        + constants.MULTIMODAL_VLLM_EXTRA_CONTAINERS
        + constants.MULTIMODAL_AGENTIC_EXTRA_CONTAINERS
    )

    docker_utils._verify_stack_running_and_healthy("up_agentic", containers)


def test_multimodal_mcp_start_pipeline_vision_cpu_time_series_gpu(
    setup_multimodal_environment, multimodal_mcp_example_client, tmp_path
):
    """TC_022: 'make up_agentic MCP=true', MCP start_pipeline with vision on CPU and time series on GPU"""
    logger.info("TC_022: Testing multimodal MCP start_pipeline with vision=CPU, time series=GPU")

    if not docker_utils.check_system_gpu_devices():
        pytest.skip("No GPU devices detected on this system")
    assert os.environ.get("MCP_USERNAME") and os.environ.get("MCP_PASSWORD"), (
        "MCP_USERNAME/MCP_PASSWORD missing from the test environment"
    )

    app_dir = constants.MULTIMODAL_APPLICATION_DIRECTORY
    mcp_server = constants.MULTIMODAL_MCP_SERVER_CONTAINER
    tsam = constants.CONTAINERS["time_series_analytics"]["name"]
    containers = (
        constants.get_app_config(constants.MULTIMODAL_SAMPLE_APP)["multimodal_container_list"]
        + constants.MULTIMODAL_VLLM_EXTRA_CONTAINERS
        + constants.MULTIMODAL_AGENTIC_EXTRA_CONTAINERS
        + [mcp_server]
    )

    # Step 1: deploy the agentic stack with the MCP server
    docker_utils._verify_stack_running_and_healthy("up_agentic MCP=true", containers)

    # Step 2: trust the gateway certificate
    ca_file = str(tmp_path / "mcp-gateway-ca.pem")
    docker_utils.assert_condition(
        docker_utils.fetch_mcp_gateway_certificate(ca_file), "Failed to obtain the gateway certificate"
    )
    host_ip = os.environ.get("HOST_IP", docker_utils.HOST_IP)
    mcp_url = f"https://{host_ip}:{constants.CONTAINERS['nginx_proxy']['https_port']}/mcp"

    def call(tool, arguments=None):
        return docker_utils.call_mcp_tool(
            multimodal_mcp_example_client, tool, mcp_url, ca_file, arguments, app_dir=app_dir
        )

    # Step 3: discover tools
    described = call("describe")
    tool_names = {tool["name"] for tool in described["tools"]}
    expected_tools = {"start_pipeline", "stop_pipeline", "get_pipeline_status"}
    assert expected_tools <= tool_names, f"describe is missing tools: {expected_tools - tool_names}"

    # Step 4: pipelines must not auto-start with MCP=true
    status = call("get_pipeline_status")
    assert status["time_series"].get("status") != "enabled", f"Time series should wait for start_pipeline: {status}"
    active = [p for p in status["dlstreamer"] if p.get("state") in ("QUEUED", "RUNNING")]
    assert not active, f"DL Streamer pipelines should wait for start_pipeline: {status}"

    # Step 5: start pipelines with vision on CPU and time series on GPU
    started = call("start_pipeline", {"vision_inf_device": "CPU", "time_series_inf_device": "GPU"})
    assert started.get("time_series_inf_device") == "GPU", f"Time series was not started on GPU: {started}"
    assert started.get("dlsps_inf_device", "CPU") == "CPU", f"Vision was not started on CPU: {started}"
    assert docker_utils.verify_sklearnex_device_offload(
        tsam, "GPU", timeout=constants.WIND_TURBINE_GPU_LOG_TIMEOUT
    ), "sklearnex did not confirm accelerated GPU inference in time series logs"

    status = call("get_pipeline_status")
    assert status["time_series"].get("status") == "enabled", f"Time series task is not enabled: {status}"
    active = [p for p in status["dlstreamer"] if p.get("state") in ("QUEUED", "RUNNING")]
    assert active, f"No active DL Streamer pipeline after start_pipeline: {status}"

    # Step 6: wait for fused results and pick a timestamp
    deadline = time.time() + constants.MCP_ANALYTICS_OUTPUT_TIMEOUT
    while True:
        insights = call("list_insights_data", {"page": 1, "page_size": 10})
        if insights["rows"] or time.time() >= deadline:
            break
        time.sleep(constants.WIND_TURBINE_POLL_INTERVAL * 2)
    assert insights["rows"], f"No fused results within {constants.MCP_ANALYTICS_OUTPUT_TIMEOUT}s: {insights}"
    selected_time = insights["rows"][0]["time"]

    # Step 7: explain one result once the VLM has finished loading
    deadline = time.time() + constants.MULTIMODAL_VLLM_READY_TIMEOUT
    while True:
        explained = call("explain", {"selected_time": selected_time})
        if explained.get("status") != "loading" or time.time() >= deadline:
            break
        time.sleep(30)
    assert explained.get("status") != "loading", (
        f"vLLM not ready within {constants.MULTIMODAL_VLLM_READY_TIMEOUT}s: {explained}"
    )
    assert explained.get("markdown"), f"explain returned no explanation: {explained}"

    # Step 8: run the agent and wait for its results
    run = call("run_agent", {"time_range": "30s"})
    run_id = run["run_id"]
    deadline = time.time() + constants.MULTIMODAL_AGENT_RUN_TIMEOUT
    while True:
        run_result = call("get_run_results", {"run_id": run_id})
        if run_result["phase"] in ("completed", "error") or time.time() >= deadline:
            break
        time.sleep(15)
    assert run_result["phase"] == "completed", f"Agent run {run_id} did not complete: {run_result}"

    # Step 9: stop pipelines
    stopped = call("stop_pipeline")
    assert stopped["stopped_pipeline_ids"], f"stop_pipeline did not stop the DL Streamer pipeline: {stopped}"
    assert stopped.get("stopped_time_series_task"), f"stop_pipeline did not stop the time series task: {stopped}"
