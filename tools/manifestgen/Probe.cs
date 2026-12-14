using EpicGames.Serialization;
public static class Dump {
  public static void Run(CbField f, string indent, int depth) {
    if (depth > 5) return;
    Console.WriteLine($"{indent}{f.GetName()} : {f.TypeWithFlags}");
    var t = f.TypeWithFlags.ToString();
    if (t.Contains("Object")) { foreach (var c in f.AsObject()) Run(c, indent + "  ", depth + 1); }
    else if (t.Contains("Array")) {
      var a = f.AsArray();
      Console.WriteLine($"{indent}  [count={a.Count}]");
      int i = 0;
      foreach (var c in a) { if (i++ >= 2) break; Run(c, indent + "  ", depth + 1); }
    } else if (t.Contains("String")) Console.WriteLine($"{indent}  = \"{f.AsString()}\"");
    else if (t.Contains("Bool")) Console.WriteLine($"{indent}  = {f.AsBool()}");
  }
}
