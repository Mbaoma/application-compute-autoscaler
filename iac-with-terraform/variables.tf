variable "minio_access_key" {
  description = "MinIO access key injected into worker containers as MINIO_ACCESS_KEY and used as the MinIO root user"
  type        = string
  sensitive   = true
}

variable "minio_secret_key" {
  description = "MinIO secret key injected into worker containers as MINIO_SECRET_KEY and used as the MinIO root password"
  type        = string
  sensitive   = true
}

variable "simulation_pidfile" {
  description = "Path to the pidfile inside each worker container that the watchdog reads"
  type        = string
  default     = "/run/simulation.pid"
}

variable "worker_count" {
  description = "Number of worker containers to provision"
  type        = number
  default     = 1

  validation {
    condition     = var.worker_count >= 1 && var.worker_count <= 4
    error_message = "worker_count must be between 1 and 4"
  }
}