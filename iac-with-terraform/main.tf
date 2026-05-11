#-------- LOCAL VARIABLES ---------------------- #
locals {
  project_prefix       = "savannah"
  minio_container_name = "${local.project_prefix}-minio"
  minio_bucket         = "savannah-checkpoints"
  minio_endpoint_url   = "http://${local.minio_container_name}:9000"

  worker_env = [
    "MINIO_ACCESS_KEY=${var.minio_access_key}",
    "MINIO_SECRET_KEY=${var.minio_secret_key}",
    "MINIO_ENDPOINT_URL=${local.minio_endpoint_url}",
    "AETHER_BUCKET=${local.minio_bucket}",
    "SIMULATION_PIDFILE=${var.simulation_pidfile}",
  ]
}

#-------- DOCKER NETWORK -------------------- #
resource "docker_network" "private_network" {
  name = "savannah-private-docker-bridge"
}

#-------- DOCKER VOLUME -------------------- #
resource "docker_volume" "persistent_volume" {
  name = "savannah-persistent-volume"
}

#-------- MINIO CONTAINERS -------------------- #
# Pulls the image
resource "docker_image" "minio" {
  name = "${local.project_prefix}-minio:latest"

  build {
    context    = "${path.module}/.."
    dockerfile = "docker/Dockerfile.minio-container"
  }

  keep_locally = true
}

# Create a container
resource "docker_container" "minio" {
  name  = local.minio_container_name
  image = docker_image.minio.image_id

  command = [
    "server",
    "/checkpoints",
    "--address",
    ":9000",
    "--console-address",
    ":9001",
  ]

  env = [
    "MINIO_ROOT_USER=${var.minio_access_key}",
    "MINIO_ROOT_PASSWORD=${var.minio_secret_key}",
  ]

  restart = "unless-stopped"

  volumes {
    volume_name    = docker_volume.persistent_volume.name
    container_path = "/checkpoints"
  }

  networks_advanced {
    name = docker_network.private_network.name
  }
}

#-------- WORKER CONTAINERS -------------------- #
# Pulls the image
resource "docker_image" "worker" {
  name = "${local.project_prefix}-worker:latest"

  build {
    context    = "${path.module}/.."
    dockerfile = "docker/Dockerfile.worker-container"
  }

  keep_locally = true
}

# Create a container
resource "docker_container" "worker" {
  count = var.worker_count

  name       = format("%s-worker-%02d", local.project_prefix, count.index + 1)
  image      = docker_image.worker.image_id
  hostname   = format("%s-worker-%02d", local.project_prefix, count.index + 1)
  privileged = true
  restart    = "unless-stopped"

  env = local.worker_env

  tmpfs = {
    "/run"      = "rw,noexec,nosuid,size=64m"
    "/run/lock" = "rw,noexec,nosuid,size=16m"
    "/tmp"      = "rw,noexec,nosuid,size=256m"
  }

  volumes {
    host_path      = "/sys/fs/cgroup"
    container_path = "/sys/fs/cgroup"
    read_only      = false
  }

  networks_advanced {
    name = docker_network.private_network.name
  }

  depends_on = [docker_container.minio]
}

