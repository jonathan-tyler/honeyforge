connection = ActiveRecord::Base.connection.select_one(
  "SELECT host(inet_client_addr()) AS client, host(inet_server_addr()) AS server, " \
    "inet_server_port() AS port, current_user AS role, " \
    "(SELECT rolsuper FROM pg_roles WHERE rolname = current_user) AS superuser"
)

expected = {
  "client" => "192.0.2.2", "server" => "192.0.2.6", "port" => 5432,
  "role" => "openproject", "superuser" => false
}

raise "Not connected to the expected private, non-superuser database session" unless connection == expected

job = IsolationProofJob.perform_later
raise "Could not enqueue the disposable job" unless job.successfully_enqueued?

puts "DURABLE_MEMORY_JOB #{job.job_id}"
