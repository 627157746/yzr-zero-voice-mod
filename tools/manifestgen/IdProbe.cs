using EpicGames.Serialization;
public static class IdProbe {
  public static void Run(string path) {
    var o = new CbObject(File.ReadAllBytes(path));
    var es = o.Find("oplog").AsObject().Find("entries").AsArray();
    int n=0;
    foreach (var f in es) {
      var e = f.AsObject();
      string pkg=""; byte[] idb=null; string fn=""; string oidStr="";
      foreach (var g in e) {
        var gn = g.GetName().ToString();
        if (gn=="packagestoreentry") {
          foreach (var h in g.AsObject())
            if (h.GetName().ToString()=="packagename") pkg=h.AsString();
        } else if (gn=="bulkdata") {
          foreach (var h in g.AsArray()) {
            foreach (var k in h.AsObject()) {
              var kn=k.GetName().ToString();
              if (kn=="id") { var oid = k.AsObjectId(); idb = System.Text.Encoding.ASCII.GetBytes(oid.GetHashCode().ToString()); oidStr = oid.ToString(); }
              else if (kn=="filename") fn=k.AsString();
            }
            break;
          }
        }
      }
      if (pkg.Contains("Hun") || pkg.Contains("VO_CN"))
        Console.WriteLine($"{pkg}\n   id={BitConverter.ToString(idb)}\n   fn={fn}");
      if (++n>0 && n>=470) break;
    }
  }
}
