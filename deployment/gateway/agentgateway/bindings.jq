def owner: "io.honeyforge.agentgateway.proof";

def fixture_file:
    if $service == "gateway" then "config.yaml"
    elif $service == "probe" then "probe.py"
    else "standin.py" end;

def expected_networks:
    if $service == "excluded-upstream" then [$project + "_excluded"]
    elif $service == "probe" then [$project + "_excluded", $project + "_routes"]
    else [$project + "_routes"] end;

def ipv4_endpoint:
    type == "string" and test("^([0-9]{1,3}\\.){3}[0-9]{1,3}$") and . != "0.0.0.0" and
    (split(".") | all(.[]; tonumber < 256));

def attached_networks:
    .NetworkSettings.Networks
    | type == "object" and keys == expected_networks and
      all(to_entries[]; .value.NetworkID == $networks[.key] and
          (.value.IPAddress | ipv4_endpoint));

def readonly_bind:
    .type == "bind" and (.options | type == "array" and index("ro") != null and index("rw") == null);

def fixture_bind($file):
    readonly_bind and .source == ($directory + "/" + $file) and
    .destination == ("/fixture/" + $file);

# Podman supplies these virtual mounts even without additional host binds.
def virtual_mount:
    [.destination, .type, .source] | IN(
        ["/proc", "proc", "proc"],
        ["/sys", "sysfs", "sysfs"],
        ["/sys/fs/cgroup", "cgroup", "cgroup"],
        ["/sys/fs/cgroup", "cgroup2", "cgroup"],
        ["/dev", "tmpfs", "tmpfs"],
        ["/dev/pts", "devpts", "devpts"],
        ["/dev/mqueue", "mqueue", "mqueue"]
    );

def generated_bind($container):
    . as $mount
    | ({
        "/etc/hosts": $container.HostsPath,
        "/etc/hostname": $container.HostnamePath,
        "/etc/resolv.conf": $container.ResolvConfPath,
        "/dev/shm": ($container.OCIConfigPath | sub("/config\\.json$"; "/shm")),
        "/run/.containerenv": ($container.HostnamePath // "" | sub("/hostname$"; "/.containerenv"))
    }[$mount.destination]) as $expected
    | readonly_bind and
      ($expected | type == "string" and startswith("/") and test("/" + $id + "/userdata/[^/]+$")) and
      .source == $expected;

def effective_mounts($container; $file):
    .mounts
    | type == "array" and
      (map(.destination) | length == (unique | length)) and
      any(.[]; fixture_bind($file)) and
      all(.[]; fixture_bind($file) or virtual_mount or generated_bind($container));

def container_bindings:
    if length == 1 and (.[0] | type == "array" and length == 1) and ($spec | length == 1)
    then .[0][0] else error("missing exact container inspection or OCI spec") end
    | . as $container
    | fixture_file as $file
    | (.NetworkSettings.SandboxKey | select(type == "string" and startswith("/"))) as $netns
    | if .Id == $id and .Name == ($project + "_" + $service + "_1") and
         .Config.Labels[owner] == $project and .Config.Labels["com.docker.compose.service"] == $service and
         .State.Status == "initialized" and .State.Running == false and
         (.HostConfig | has("PortBindings") and (.PortBindings == {} or .PortBindings == null)) and
         (.Mounts | type == "array" and length == 1 and all(.[]; .Type == "bind" and .RW == false and
             .Source == ($directory + "/" + $file) and .Destination == ("/fixture/" + $file))) and
         attached_networks and
         ($spec[0] | .root.readonly == true and effective_mounts($container; $file) and
             ([.linux.namespaces[] | select(.type == "network")] == [{"type": "network", "path": $netns}]) and
             (.hooks == null or .hooks == {}))
      then {id: .Id, service: $service, state: .State.Status, mounts: $spec[0].mounts,
            networks: (.NetworkSettings.Networks | keys)}
      else error("unverified pre-start bindings for " + $service + " (" + $id + ")") end;

container_bindings
