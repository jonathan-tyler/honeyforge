def expected_services:
    ["excluded-upstream", "gateway", "mcp-upstream", "model-upstream"]
    + (if $count == 5 then ["probe"] else [] end);

def expected_network:
    if .service == "excluded-upstream" then $project + "_excluded" else $project + "_routes" end;

def container_bindings:
    map({id: .Id, name: .Name, image: .ImageName, state: .State.Status,
         service: .Config.Labels["com.docker.compose.service"],
         networks: ((.NetworkSettings.Networks // {}) | keys),
         published: .HostConfig.PortBindings, mounts: [.Mounts[] | {Destination, RW}]})
    | if (map(.service) | sort) == expected_services and
         all(.[]; (.published | length) == 0 and (.mounts | length) == 1 and
                  all(.mounts[]; .RW == false) and
                  (if .service == "probe" then .state == "exited"
                   else .state == "running" and .networks == [expected_network] end))
      then . else error("unexpected service state, network, port publication or mount") end;

def network_bindings:
    map({id, name, internal})
    | if all(.[]; .internal) and (map(.name) | sort) == [$project + "_excluded", $project + "_routes"]
      then . else error("unexpected network identity or exposure") end;

if $kind == "containers" then container_bindings
elif $kind == "networks" then network_bindings
else error("unknown binding kind") end
