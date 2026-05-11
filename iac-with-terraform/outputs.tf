output "private_network_name" {
  description = "Private bridge network that isolates worker and MinIO traffic."
  value       = docker_network.private_network.name
}

output "checkpoint_volume_name" {
  description = "Docker volume that persists MinIO checkpoint data across terraform apply cycles."
  value       = docker_volume.persistent_volume.name
}

output "minio_container_name" {
  description = "MinIO container."
  value       = docker_container.minio.name
}

output "minio_endpoint_url" {
  description = "Private endpoint URL used by workers to upload checkpoint state."
  value       = local.minio_endpoint_url
}

output "worker_container_names" {
  description = "Provisioned worker containers."
  value       = [for worker in docker_container.worker : worker.name]
}
