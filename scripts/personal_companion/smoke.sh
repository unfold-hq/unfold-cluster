#!/bin/sh
set -eu
volume=$(docker volume create)
container=
cleanup() {
  if [ -n "$container" ]; then docker rm -f "$container" >/dev/null; fi
  docker volume rm "$volume" >/dev/null
}
trap cleanup EXIT
for pass in 1 2; do
  container=$(docker run -d --log-driver none --pull=never --platform linux/amd64 \
    --network none --read-only --cap-drop ALL --security-opt=no-new-privileges \
    --user 1000:1000 --pids-limit 128 --cpus=1 --memory=2g --tmpfs /tmp:rw,nosuid,nodev \
    -v "$volume:/workspace" -e ORCA_INSTANCE_ID=personal-synthetic unfold-personal-companion:local)
  docker exec "$container" node -e '
    const fs = require("node:fs")
    const net = require("node:net")
    const limit = Date.now() + 45000
    function probe() {
      const socket = net.createConnection(6770, "127.0.0.1")
      socket.once("error", () => {
        if (Date.now() > limit) process.exit(1)
        setTimeout(probe, 300)
      })
      socket.once("connect", () => {
        socket.destroy()
        const client = new WebSocket("ws://127.0.0.1:6770")
        const timeout = setTimeout(() => process.exit(1), 5000)
        client.onopen = () => client.send(JSON.stringify({id:"unpaired",method:"project.list"}))
        client.onmessage = () => process.exit(1)
        client.onerror = () => process.exit(1)
        client.onclose = event => {
          clearTimeout(timeout)
          if (event.code !== 4001) process.exit(1)
        }
        const identity = require("node:crypto").createHash("sha256").update(fs.readFileSync(".unfold/host-installation.json")).digest("hex")
        if (process.argv[1] === "1") fs.writeFileSync("installation.snapshot", identity, {flag:"wx"})
        else if (fs.readFileSync("installation.snapshot","utf8") !== identity) process.exit(1)
        if (process.argv[1] === "1") fs.writeFileSync("project.txt", "retained", {flag:"wx"})
        else if (fs.readFileSync("project.txt","utf8") !== "retained") process.exit(1)
      })
    }
    probe()
  ' "$pass"
  docker stop -t 20 "$container" >/dev/null
  test "$(docker inspect -f '{{.State.ExitCode}}' "$container")" = 0
  docker rm "$container" >/dev/null
  container=
done
echo "Project and host identity survived container replacement"
