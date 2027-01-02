const http = require('node:http')
const fs = require('node:fs')
const config = require('./runner.json')
const catalog = JSON.parse(fs.readFileSync('/catalog/catalog', 'utf8'))
const sources = {
  instructions: 'webgrip/agent-instructions',
  release: 'forgejo.webgrip.dev/webgrip/semantic-release',
  installer: 'forgejo.webgrip.dev/webgrip-talos/installer-unfold-metal',
  disk: 'forgejo.webgrip.dev/webgrip-talos/disk-unfold-metal'
}
config.hostRules.push({matchHost: 'http://127.0.0.1:17357'})
config.customDatasources = {}
config.packageRules = []
for (const [source, name] of Object.entries(sources)) {
  const url = 'http://127.0.0.1:17357/' + source
  config.customDatasources[source] = {defaultRegistryUrlTemplate: url}
  config.packageRules.push({
    matchDepNames: [name],
    overrideDatasource: 'custom.' + source,
    registryUrls: [url]
  })
}
http.createServer((request, response) => {
  const source = request.url.slice(1)
  if (request.method !== 'GET' || !Object.hasOwn(sources, source) || !catalog[source]?.releases?.length) {
    response.writeHead(404).end()
    return
  }
  response.writeHead(200, {'Content-Type': 'application/json'})
  response.end(JSON.stringify(catalog[source]))
}).listen(17357, '127.0.0.1').unref()
module.exports = config
