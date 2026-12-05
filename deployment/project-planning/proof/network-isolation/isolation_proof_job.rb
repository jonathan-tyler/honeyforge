# frozen_string_literal: true

class IsolationProofJob < ActiveJob::Base
  queue_as :default

  def perform
    job = GoodJob::CurrentThread.job
    raise "Expected the designated GoodJob execution" unless job&.active_job_id == job_id

    attempt = job.executions.sole
    raise "Expected an unfinished execution" if attempt.finished_at

    # Both IDs come from GoodJob UUID columns. Use raw PG to send the exact
    # statement the observer matches, without Rails query-log tags.
    statement = "SELECT pg_sleep(20) /* isolation-proof #{job.active_job_id} #{attempt.id} */"

    ActiveRecord::Base.connection_pool.with_connection do |connection|
      connection.raw_connection.exec(statement).clear
    end
  end
end
