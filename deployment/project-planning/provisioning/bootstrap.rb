class DurableMemorySeeder < RootSeeder
  private

  def seed_demo_data
    # Basic types, roles, and administrator only; do not install demo projects.
  end
end

Seeder.log_to_stdout!
DurableMemorySeeder.new(raise_on_unknown_language: true).seed!
McpConfiguration.server_config.update!(enabled: false)
