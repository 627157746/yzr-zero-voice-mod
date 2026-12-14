// packagestore.manifest 工业级条目追加器（UE CompactBinary）
using EpicGames.Serialization;

if (args.Length < 3)
{
    Console.Error.WriteLine("用法: manifestgen <refManifest> <outManifest> <pairs.txt>");
    return 1;
}

string refPath = args[0], outPath = args[1], pairsPath = args[2];
var srcObj = new CbObject(File.ReadAllBytes(refPath));
var oplogObj = srcObj.Find("oplog").AsObject();
var entries = oplogObj.Find("entries").AsArray();

var elems = new List<CbField>();
foreach (var f in entries) elems.Add(f);

// 提取 Stand 作为原型模板
var proto = elems[elems.Count - 1].AsObject();
CbField protoBd = default;
foreach (var f in proto)
{
    if (f.GetName().ToString() == "bulkdata") protoBd = f;
}
CbField protoId = default;
foreach (var f in protoBd.AsArray())
{
    foreach (var k in f.AsObject())
        if (k.GetName().ToString() == "id") protoId = k;
    break;
}

var newOnes = new List<(string pkg, string file)>();
foreach (var line in File.ReadAllLines(pairsPath))
{
    if (string.IsNullOrWhiteSpace(line)) continue;
    var p = line.Split('\t');
    newOnes.Add((p[0].Trim(), p[1].Trim()));
}
Console.WriteLine($"现有条目: {elems.Count}，待追加新条目: {newOnes.Count}");

var w = new CbWriter();
w.BeginObject();
w.BeginObject("oplog");
foreach (var f in oplogObj)
    if (f.GetName().ToString() != "entries") w.WriteField(f);

w.BeginArray("entries", CbFieldType.Object);
foreach (var e in elems) w.WriteFieldValue(e);

foreach (var (pkg, file) in newOnes)
{
    w.BeginObject();
    w.BeginObject("packagestoreentry");
    w.WriteString("packagename", pkg);
    w.EndObject();
    w.BeginArray("packagedata", CbFieldType.Object);
    w.EndArray();
    w.BeginArray("bulkdata", CbFieldType.Object);
    w.BeginObject();
    w.WriteField(protoId);
    w.WriteString("filename", file);
    w.EndObject();
    w.EndArray();
    w.EndObject();
}
w.EndArray();
w.EndObject();
w.EndObject();

var outBytes = w.ToByteArray();
File.WriteAllBytes(outPath, outBytes);

var chk = new CbObject(File.ReadAllBytes(outPath));
int cnt = chk.Find("oplog").AsObject().Find("entries").AsArray().Count;
Console.WriteLine($"成功写出 {outBytes.Length}B，验证 entries 总数: {cnt}");
return 0;
