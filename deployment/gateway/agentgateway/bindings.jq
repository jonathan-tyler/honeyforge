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

# Podman uses the runtime directory for resolver files and the static directory
# for any passwd/group files synthesized from the image.
def generated_bind($container):
    . as $mount
    | ({
        "/etc/hosts": $container.HostsPath,
        "/etc/hostname": $container.HostnamePath,
        "/etc/resolv.conf": $container.ResolvConfPath,
        "/dev/shm": ($container.OCIConfigPath | sub("/config\\.json$"; "/shm")),
        "/run/.containerenv": ($container.HostnamePath |
            if type == "string" and endswith("/hostname") then sub("/hostname$"; "/.containerenv")
            else null end),
        "/etc/passwd": ($container.StaticDir + "/passwd"),
        "/etc/group": ($container.StaticDir + "/group")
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
    .[1] as $spec
    | if length == 2 and (.[0] | type == "array" and length == 1)
    then .[0][0] else error("missing exact container inspection or OCI spec") end
    | . as $container
    | fixture_file as $file
    | (.NetworkSettings.SandboxKey | select(type == "string" and startswith("/"))) as $netns
    | if (.Mounts | type == "array" and length == 1 and all(.[]; .Type == "bind" and .RW == false and
             .Source == ($directory + "/" + $file) and .Destination == ("/fixture/" + $file))) and
         attached_networks and
         ($spec | .root.readonly == true and effective_mounts($container; $file) and
             ([.linux.namespaces[] | select(.type == "network")] == [{"type": "network", "path": $netns}]) and
             (.hooks == null or .hooks == {}))
       then {id: .Id, service: $service, state: .State.Status, pid: .State.Pid, mounts: $spec.mounts,
            networks: (.NetworkSettings.Networks | keys)}
      else error("unverified pre-start bindings for " + $service + " (" + $id + ")") end;

container_bindings
