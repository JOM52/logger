import pickle,datetime as dt,collections
from zoneinfo import ZoneInfo
R=pickle.load(open('rows.pkl','rb'))
ZH=ZoneInfo('Europe/Zurich'); UTC=dt.timezone.utc
P=lambda s:dt.datetime.strptime(s,'%Y-%m-%d %H:%M:%S')
# ancien tN (1..14) -> nouvelle colonne (selon sensor_id identiques)
MAP={1:'t0',2:'t1',3:'t2',4:'t3',5:'t4',13:'t5',14:'t6',6:'t7',7:'t8',8:'t9',9:'t11',10:'t12',11:'t13',12:'t14'}
NEW=['t%d'%i for i in range(21)]
out={}  # time_stamp UTC -> (values, source)
stats=collections.Counter(); bad85=0
def add(ts,vals,src):
    global bad85
    if all(float(v)==0 for v in vals): stats['ligne_tout_zero_ignoree']+=1; return
    row={c:-333.0 for c in NEW}
    for i,v in enumerate(vals,1):
        f=float(v)
        if f==85 or (f==0 and i!=12): f=-333.0; bad85+=1
        row[MAP[i]]=f
    k=ts.strftime('%Y-%m-%d %H:%M:%S')
    if k in out: stats['doublon_time_stamp_ignore']+=1; return
    out[k]=(row,src); stats[src]+=1
for key,src in [(('tempLogger','tLog','tLogBak'),'tLog.tLogBak'),(('tempLogger','tLog','tLog'),'tLog.tLog'),(('tempLogger','tlogger','tLog'),'tlogger.tLog (dump_tempLogger)')]:
    for r in R[key]: add(P(r[1]),r[3:17],src)          # timeStamp = UTC
for r in R[('tlogger_bak','tlogger','tLog')]:
    loc=P(r[1]).replace(tzinfo=ZH)                       # timeAcquis = heure locale
    add(loc.astimezone(UTC).replace(tzinfo=None),r[2:16],'tlogger.tLog (tlogger_bak)')
ks=sorted(out)
with open('/mnt/project-files/import_historique_2016_2017/tlog_historique_2016_2017.sql','w') as f:
    f.write("-- Historique logger 2016-11-18 -> 2017-06-24, converti au format actuel de logger.tlog\n")
    f.write("-- time_stamp en UTC. Capteurs absents a l'epoque = -333. s10..s31 = NULL (non mesures).\n")
    f.write("-- Sources : dump_tempLogger.sql (tLog.tLogBak, tLog.tLog, tlogger.tLog) et tlogger_bak.sql (tlogger.tLog)\n")
    f.write("SET time_zone='+00:00';\nDROP TABLE IF EXISTS tlog_hist;\n")
    f.write("CREATE TABLE tlog_hist (\n"+''.join(f"  `{c}` double NOT NULL,\n" for c in NEW)+"  `time_stamp` timestamp NOT NULL,\n  `source` varchar(40) NOT NULL,\n  KEY i_date (time_stamp)\n);\n")
    for i in range(0,len(ks),1000):
        f.write("INSERT INTO tlog_hist VALUES\n")
        f.write(",\n".join("("+",".join(repr(out[k][0][c]) for c in NEW)+f",'{k}','{out[k][1]}')" for k in ks[i:i+1000])+";\n")
print(stats, 'valeurs 85 ou 0 (hors exterieur) ->-333:',bad85,'total',len(out),ks[0],ks[-1])
