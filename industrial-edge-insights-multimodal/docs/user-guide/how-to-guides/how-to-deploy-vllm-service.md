# Deploy the vLLM Service for Defect Explanation

This section shows how to deploy the multimodal sample application with the vLLM service
enabled using the Makefile targets.

## Minimum System Requirements

In addition to the [minimum requirements](../get-started/system-requirements.md#minimum-requirements) and [software requirements](../get-started/system-requirements.md#software-requirements) of the sample application, the vLLM service requires the following:

| Component    | Minimum Requirement                                 |
|--------------|-----------------------------------------------------|
| **Hardware** | Intel® Core™ Ultra Series 3 (Panther Lake/PTL) processor or newer |
| **RAM**      | Minimum 32 GB                                       |
| **Storage**  | Minimum 256 GB (512 GB recommended)                 |

The platform check accepts Panther Lake (PTL) and newer Intel Core Ultra series,
including Nova Lake (NVL), the codename for Intel's upcoming Core Ultra Series 4
processors. It checks the Intel vendor and Core Ultra series in the CPU model
name. For unbranded engineering samples (for example, `Genuine Intel(R) 0000`),
it also recognizes PTL by CPU family 6/model 204 and NVL by family 18/model 1 or 3.
Unknown unbranded platforms are rejected rather than inferred from higher CPU
family/model numbers. Run `make check_hardware` to check the CPU before deployment.

Passing this check does not imply platform validation. Newer platforms also
require compatible GPU drivers and inference runtimes; only the hardware listed
below has been validated.

### Validated Platforms

| Product / Family                                                            | Validated inference device |
|-----------------------------------------------------------------------------|----------------------------|
| Intel® Core™ Ultra Processors Series 3 (Intel Core Ultra 7 356H, 16 Cores, 32GB) | iGPU                       |


## Prerequisites

1. Ensure the `.env` file is configured with valid values for:

   > [!NOTE]
   >
   > - If you are trying to deploy it on Ubuntu 26.04, update the `DLSTREAMER_PIPELINE_SERVER_IMAGE` value in .env
  >   to `intel/dlstreamer-pipeline-server:2026.3.0-ubuntu26-rc4` before deployment.

   - `HOST_IP`
   - `INFLUXDB_USERNAME`, `INFLUXDB_PASSWORD`
   - `VISUALIZER_GRAFANA_USER`, `VISUALIZER_GRAFANA_PASSWORD`
   - `MTX_WEBRTCICESERVERS2_0_USERNAME`, `MTX_WEBRTCICESERVERS2_0_PASSWORD`
   - `S3_STORAGE_USERNAME`, `S3_STORAGE_PASSWORD`
   - `SEAWEEDFS_WEB_AUTH_USER`, `SEAWEEDFS_WEB_AUTH_PASSWORD`
   - `VLLM_GPU_MEMORY_UTILIZATION`: fraction of the memory available to the GPU that vLLM preallocates
     (VRAM on discrete GPU; shared system memory on integrated GPU). Set it to
     `memory to allocate to vLLM (GB) / total memory available to the GPU (GB)`. For the default
     setup (Qwen3.5-2B fp8 + LoRA adapter, 8192 max context), vLLM is budgeted 8.5 GB: set `0.27` for
     32 GB, `0.19` for 45 GB, or `0.13` for 64 GB of memory.

2. Review the [Unsloth Qwen3.5-2B license](https://huggingface.co/unsloth/Qwen3.5-2B/blob/main/LICENSE) prior to deployment.

   > [!NOTE]
   > The [Low-Rank Adaptation (LoRA) adapter](https://huggingface.co/Intel/qwen3.5-2b-vlm-weld-explainability-lora) was specifically trained on a subset of the [Intel Robotic Welding Multimodal Dataset](https://huggingface.co/datasets/IntelLabs/Intel_Robotic_Welding_Multimodal_Dataset) and may not generalize to generic weld datasets.

## Deploy the vLLM Service

1. Run the Makefile target:

   ```bash
   cd industrial-edge-insights-multimodal
   make up_vllm
   ```

   > [!NOTE]
   > On the first run, `make up_vllm` automatically downloads the `Unsloth Qwen3.5-2B` model and
   > the fine-tuned LoRA adapter through the model-download microservice into
   > `configs/vllm/huggingface/Qwen3.5-2B` and
   > `configs/vllm/models/qwen3.5-2b-vlm-weld-explainability-lora`. To re-download the models,
  > run `make download_model`.

2. (Optional) To build from source instead of deploying the pre-built artifacts, run the
   following for a fresh build before deployment:

   ```bash
   cd industrial-edge-insights-multimodal
   make build
   make up_vllm
   ```

## Verify the Deployment

1. Check the overall stack health:

   > [!NOTE]
   > The command `make status` may show errors in containers like `ia-grafana` if
   > you have not logged in to the Grafana dashboard for the first time, or if your session has
   > timed out. Log in to the Grafana dashboard, and if the dashboard works correctly, ignore
   > `user token not found` and other minor errors in the Grafana logs.

   ```bash
   cd industrial-edge-insights-multimodal
   make status
   ```

2. Confirm that the vLLM container is running:

   ```bash
   docker ps --filter "name=vllm-server"
   ```

3. Inspect vLLM logs:

   ```bash
   docker logs -f vllm-server
   ```

4. Check the output in Grafana dashboard:
   - Use the link `https://127.0.0.1:3000` to open the Grafana dashboard in a browser, preferably
     the Chrome browser.
   - Log in to the Grafana dashboard using the `VISUALIZER_GRAFANA_USER` and `VISUALIZER_GRAFANA_PASSWORD`
     values from the `.env` file:

     ![Grafana login](../_assets/login_wt.png)

   - After logging in, click **Dashboards**:
     ![Menu view](../_assets/dashboard.png)

   - Select **Multimodal Weld Defect Detection Explainability Dashboard**:
     ![Multimodal Weld Defect Detection Explainability Dashboard](../_assets/grafana_dashboard_selection_vllm.png)

   - The following appears:

     ![vLLM Reasoning for weld data](../_assets/vllm_response.png)


## Stop the Deployment

To bring down the full stack:

```bash
cd industrial-edge-insights-multimodal
make down
```

> [!NOTE]
> The vLLM service can leave memory in use after `make down`. If memory usage is still high, clear the
> page cache as described in [Troubleshooting](#troubleshooting).

## Troubleshooting

- `vllm-server` startup delay after deployment
  The `vllm-server` service can take about 10 minutes to fully come up after `make up_vllm`.
  This is expected as the model initializes and loads into memory.

- `vllm-server` fails to start with a free or insufficient memory error, or `free -h` shows most memory as `buff/cache`
  Reading the model files fills the Linux page cache. The kernel can reclaim it, but vLLM checks
  the free memory at startup, so cached pages can make that check fail. Free the page cache and
  run `make up_vllm` again:

  ```bash
  sync; echo 3 | sudo tee /proc/sys/vm/drop_caches
  ```

  > [!NOTE]
  > This only drops clean cached pages, so no data is lost. The cache refills as files are read
  > again. Use this command also if the cache memory is still blocked after `make down` command execution.

- `Error: configs/vllm/models directory does not exist.`
  Run `make download_model` to download the model and adapter into the expected directories.

- `Error: configs/vllm/models directory is empty.`
  Run `make download_model` before running `make up_vllm`.

- `ERROR: model-download-vllm service did not become ready in time` or a failed download job
  Inspect the service logs with `docker logs vllm-model-download`. If you are behind a proxy,
  ensure `http_proxy`/`https_proxy` are set in your environment before running
  `make download_model`.

- `HOST_IP is not set` or `HOST_IP is not a valid IPv4 address format.`
  Update `HOST_IP` in `.env` with a valid IPv4 address.

- Username and password validation failures from `check_env_variables`
  Update `.env` values so they match the Makefile validation rules.
