# application-compute-autoscaler
Infrastructure-as-Code for a local containerised environment that simulates auto-scaling physics-compute loads, with signal-driven state-save handlers on the worker nodes.

[Infrastructure-as-Code](https://codeberg.org/physics-ai-af) for a local containerised environment that simulates auto-scaling physics-compute loads, with signal-driven state-save handlers on the worker nodes.

This solution provisions:

- 1-4 Ubuntu 22.04 worker containers on a private Docker bridge network
- 1 MinIO container for checkpoint storage, mounted to a *persistent Docker volume*
- A Python watchdog daemon running inside each worker as a *systemd service*

The watchdog samples `/proc/stat` once per second, tracks a sliding 60-second CPU window, writes `/tmp/savannah_state.json`, uploads it to MinIO, sends `SIGUSR1` to the simulation process, then sends `SIGTERM` and escalates to `SIGKILL` after 10 seconds if the process does not exit.

Inside each worker, there is a background program called the watchdog. Its job is to keep an eye on the worker’s stress level.

Every second, it checks how busy the CPU is. If the worker stays overloaded for too long, the watchdog assumes the machine may crash soon and saves the progress before the crash happens. Hence, the watchdog:

- collects the worker’s current state
- saves that state into a JSON file
- uploads that file to the checkpoint storage server
- tells the simulation process to save its own internal state and then shuts the simulation down cleanly

If the process refuses to stop, the watchdog force-stops the workers as a last resort.

## Setup

### Terraform Setup Commands

```bash
terraform init
terraform fmt -recursive
terraform validate
terraform plan -out=tfplan
terraform apply tfplan
```

### Output

![terraform validate output](terraform-validate.png)
*terraform validate output*

![terraform-output](terraform-output.png)
*terraform apply output*

![running-containers](containers.png)
*running containers*

## How to pass the simulation PID to the daemon via pidfile

Instead of hardcoding the path, take the steps below to configure the *pidfile path*:

- Setup Terraform to inject `SIMULATION_PIDFILE` into each worker container.

- In the `docker/worker-entrypoint.sh`, the variables are written to the `/etc/default/aether-watchdog` file. Set the systemd unit to start the daemon with

```ini
ExecStart=/usr/bin/python3 /usr/local/bin/aether_watchdog.py --pidfile ${PIDFILE}
```

## How to scale the worker pool by adjusting var.worker_count and re-applying

Scaling the worker pool is controlled by the Terraform variable `var.worker_count`. When the value of this variable is changed, rerun the `terraform plan` and `terraform apply` commands, to update your configuration.

Example:

```hcl
variable "worker_count" {
  description = "Number of worker containers to provision"
  type        = number
  default     = 3
}
```

Then run:

```bash
terraform plan
terraform apply
```

## How to verify a checkpoint upload by inspecting the MinIO container directly with mc (MinIO client)

This setup builds a custom MinIO image that includes the `mc` client. Therefore, after a checkpoint occurs, inspect the MinIO container directly by running:

```bash
docker exec -it savannah-minio sh
```

Inside the container, run:

```bash
mc alias set local http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD"
mc ls local/savannah-checkpoints
```

To inspect the uploaded JSON:

```bash
mc cat local/savannah-checkpoints/savannah-worker-<number>/<worker-hostname>/<timestamp>.json
```

![checkpoint-file](checkpoint-file.png)
*Uploaded checkpoint file*

## Infrastructure Diagram

![infra.png](infra.png)
*infrastructure diagram*

## Note

- The values of `MINIO_SECRET_KEY` and `MINIO_ACCESS_KEY` should be at least 8 characters, else your MinIO container will be in a crash loop.

- To trigger checkpoint (manually), shutdown the watchdog, by running the following commands in a worker container:

```bash
docker exec -it savannah-worker-01 bash
systemctl stop aether_watchdog.service
```

The commands above,

- send SIGTERM to the watchdog
- the watchdog catches it
- writes a final state dump
- uploads it to MinIO, and
- exits

Next restart the watchdog:

```bash
systemctl start aether_watchdog.service
```

Then check MinIO:

```bash
docker exec -it savannah-minio sh
mc alias set local http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD"
mc ls local/savannah-checkpoints
```

![savannah-bucket-content](savannah-bucket-content.png)
*savannah bucket*
