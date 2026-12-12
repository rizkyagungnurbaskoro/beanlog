#!/bin/sh
# Read-only summary per account/workspace: record COUNTS only (no names, notes or passwords).
# Use it to confirm the personal workspace is separate and what the synthetic one holds.
#   deploy/core-workspaces.sh
export DOCKER_HOST=${DOCKER_HOST:-unix://$HOME/.docker/run/docker.sock}
docker exec beanlog-core python -c "
import sqlite3
c=sqlite3.connect('file:/data/beanlog.db?mode=ro',uri=True)
cols=lambda t:[r[1] for r in c.execute('pragma table_info(%s)'%t)]
has=lambda t:'workspace_id' in cols(t)
rows=c.execute('select u.email, w.id, w.kind from user_account u join workspace_membership m on m.user_id=u.id join workspace w on w.id=m.workspace_id order by u.id').fetchall()
for email,wid,kind in rows:
    out=[]
    for t in ('coffee','coffee_bag','brew_session','roaster'):
        out.append('%s=%s'%(t,c.execute('select count(*) from %s where workspace_id=?'%t,(wid,)).fetchone()[0] if has(t) else 'n/a'))
    live=c.execute('select count(*) from auth_session where workspace_id=? and revoked_at is null',(wid,)).fetchone()[0]
    print('%-28s workspace %s (%s): %s live_sessions=%s'%(email,wid,kind,' '.join(out),live))
"
