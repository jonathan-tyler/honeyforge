select(length == 1 and (.[0] | type == "array" and length == 1))
| .[0][0]
| select(.Id | type == "string" and test("^[a-f0-9]{64}$"))
| select(.Name == ($project + "_" + $service + "_1") and
         .Config.Labels["io.honeyforge.agentgateway.proof"] == $project and
         .Config.Labels["com.docker.compose.service"] == $service and
         .OCIRuntime == $runtime and .Pod == "" and .Dependencies == [] and .State.Running == false and
         (.HostConfig | has("PortBindings") and (.PortBindings == {} or .PortBindings == null)))
| if $id == "" then
      select(.State.Status == "created") | .Id
  else
      select(.Id == $id and .State.Status == "initialized" and
             (.State.Pid | type == "number" and . > 0 and floor == .))
      | .OCIConfigPath
      | select(type == "string" and startswith("/") and endswith("/" + $id + "/userdata/config.json"))
  end
