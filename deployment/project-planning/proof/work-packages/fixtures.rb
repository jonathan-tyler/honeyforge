require "json"
require "securerandom"

password = "Disposable!Aa9-#{SecureRandom.hex(24)}"
type = Type.find_by!(name: "Task")

User.current = User.admin.first!
project = Project.create!(
  name: "Private isolation fixture",
  identifier: "private-isolation-fixture",
  public: false,
  enabled_module_names: ["work_package_tracking"],
  types: [type]
)

other_project = Project.create!(
  name: "Unrelated isolation fixture",
  identifier: "unrelated-isolation-fixture",
  public: false
)

editor_role = ProjectRole.create!(
  name: "Fixture editor",
  permissions: %i[view_project view_work_packages add_work_packages edit_work_packages add_work_package_attachments]
)

reader_role = ProjectRole.create!(
  name: "Fixture reader",
  permissions: %i[view_project view_work_packages]
)

tokens = {}

{ "editor" => editor_role, "reader" => reader_role, "outsider" => reader_role }.each do |login, role|
  user = User.create!(
    login: login,
    firstname: "Isolation",
    lastname: login.capitalize,
    mail: "#{login}@fixture.invalid",
    password: password,
    password_confirmation: password,
    language: "en",
    status: User.statuses.fetch(:active)
  )

  membership = login == "outsider" ? other_project : project
  Member.create!(project: membership, principal: user, roles: [role])
  tokens[login] = Token::API.create!(user: user, token_name: "Disposable check").display_value
end

fixture = { project: project.id, other_project: other_project.id, type: type.id, password: password, tokens: tokens }
puts "DURABLE_MEMORY_FIXTURE #{JSON.generate(fixture)}"
