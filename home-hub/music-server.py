"""Start the existing music app on an OS-selected loopback port."""
import json,sys
sys.path.insert(0,sys.argv[1])
from music_add.web import MusicServer
server=MusicServer(('127.0.0.1',0))
print(json.dumps({'port':server.server_port}),flush=True)
try:server.serve_forever()
finally:server.server_close();server.jobs.close()
