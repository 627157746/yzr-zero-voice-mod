// 影之刃零语音 mod 工具：读取游戏 IoStore 原始字节（uasset / ubulk），并解析 Wwise 事件包结构。
// 所有路径来自环境变量（由 env.ps1 设置），缺任何一个直接报错，不猜默认值。
using System.Text;
using CUE4Parse.Compression;
using CUE4Parse.Encryption.Aes;
using CUE4Parse.FileProvider;
using CUE4Parse.MappingsProvider.Usmap;
using CUE4Parse.UE4.Objects.Core.Misc;
using CUE4Parse.UE4.Versions;
using CUE4Parse.UE4.Assets.Exports.Wwise;
using CUE4Parse.UE4.Assets;
using CUE4Parse.UE4.IO;
using CUE4Parse.UE4.IO.Objects;
using CUE4Parse.UE4.VirtualFileSystem;
using CUE4Parse.UE4.Wwise;

Console.OutputEncoding = Encoding.UTF8;

const string Usage = """
    PbzExtract <command> [args]
      raw    <packagePath> --out <dir>            导出 .uasset/.ubulk 原始字节（不解包）
      batch-raw --list <file> [--out <dir>] [--manifest <tsv>]
                                                  每行一个精确虚拟路径；至少指定导出目录或 SHA-256 清单之一
      wem    <packagePath> --out <dir>            按 RIFF 顺序切出包内所有 wem
      info   <packagePath>                       打印 BKHD/HIRC 结构与 Sound 记录
      event  <eventPath> --out <dir>              用 CUE4Parse 解事件引用的音频（支持 VO_CN 共享库）
      batch-events --list <file> --out <dir> [--filter <kw>] [--manifest <csv>]
                                                  一次挂载批处理多个事件；--list 每行可为完整包路径或裸事件名；
                                                  --filter 按 OutputPath 关键字筛语种（默认 Chinese）；
                                                  --manifest 指定后只写 TSV 清单，未命中或提取失败返回非零
      dump-media <packagePath> --out <csv>        导出 Wwise 资源库的 Hash→Offset/Size 全表（无需切 wem）
      dump-prefetch <packagePath> --out <csv>     导出资源库每个媒体的 PrefetchSize 与主流 Offset/Size
      batch-lang-media --list <file> --out <csv>
                                                  一次挂载导出多个事件的 MediaId→语言→Hash 映射
      list-keys <prefix> [--suffix .uasset] [--out <file>]
                                                  列出匹配的虚拟路径（单次挂载，不落文件）
    global option: --with <dir>  额外挂载容器目录（例如 mod 的 ~mods）
    """;

if (args.Length == 0) { Console.WriteLine(Usage); return 1; }

try
{
    using var provider = CreateProvider(Opt(args, "--with"));
    switch (args[0])
    {
        case "scan-all-vo":
            var voKeys = provider.Files.Keys
                .Where(k => k.Contains("Wwise/Events", StringComparison.OrdinalIgnoreCase))
                .Where(k => k.Contains("Hun", StringComparison.OrdinalIgnoreCase) || k.Contains("Player", StringComparison.OrdinalIgnoreCase) || k.Contains("Hero", StringComparison.OrdinalIgnoreCase))
                .OrderBy(k => k)
                .ToList();
            Console.WriteLine($"TOTAL_VO_HITS={voKeys.Count}");
            var dirGroups = voKeys.GroupBy(k => System.IO.Path.GetDirectoryName(k)!.Replace('\\', '/'));
            foreach (var g in dirGroups)
            {
                Console.WriteLine($"DIR: {g.Key} ({g.Count()} files)");
                foreach (var item in g.Take(3)) Console.WriteLine($"   SAMPLE: {System.IO.Path.GetFileName(item)}");
            }
            return 0;
        case "pkgid":
            foreach (var a in args.Skip(1))
            {
                var id = CUE4Parse.UE4.IO.Objects.FPackageId.FromName(a);
                Console.WriteLine($"{a} -> {Convert.ToHexString(BitConverter.GetBytes(id.id))}");
            }
            return 0;
        case "check-vfs":
            foreach (var vfs in provider.MountedVfs.Where(v => v.Name.Contains("zzz_") || v.Name.Contains("PBZ")))
            {
                Console.WriteLine($"VFS: {vfs.Name} (Files: {vfs.Files.Count})");
            }
            // 关键实测：检查 Vo_Plot_XG_LieFeng1_Hun_1.ubulk 读取的目标
            var testTarget = "ProjectPBZ/Content/Wwise/Events/VO/Plot/XG/Vo_Plot_XG_LieFeng1_Hun_1.ubulk";
            if (provider.Files.TryGetValue(testTarget, out var targetFile))
            {
                Console.WriteLine($"[DIAG_TEST] {testTarget} 在 VFS 中存在: Size = {targetFile.Size}");
                using var stream = targetFile.CreateReader();
                var buf = new byte[750];
                var r = stream.Read(buf, 0, 750);
                // 检查 703 处的前 16 字节
                var pfHex = Convert.ToHexString(buf.AsSpan(703, 16));
                Console.WriteLine($"[DIAG_TEST] 偏移 703 处的前 16 字节: {pfHex}");
                // 如果是 52494646 说明是 RIFF
                if (pfHex.StartsWith("52494646")) Console.WriteLine("[DIAG_TEST] 703 处已成功命中 RIFF 头！");
            }
            else
            {
                Console.WriteLine($"[DIAG_TEST] 未找到 {testTarget}！");
            }
            try
            {
                var testBytes = provider.SaveAsset("ProjectPBZ/Content/Wwise/VO_CN.uasset");
                Console.WriteLine($"[DIAG] 成功读取 VO_CN.uasset: 长度 = {testBytes.Length}");
                
                if (provider.Files.TryGetValue("ProjectPBZ/Content/Wwise/VO_CN.ubulk", out var ubulkFile))
                {
                    Console.WriteLine($"[DIAG] VO_CN.ubulk 在 Files 中: Size = {ubulkFile.Size}");
                    using var stream = ubulkFile.CreateReader();
                    var buf = new byte[16];
                    var r = stream.Read(buf, 0, 16);
                    Console.WriteLine($"[DIAG] VO_CN.ubulk 前 16 字节: {Convert.ToHexString(buf.AsSpan(0, r))}");
                }
            }
            catch (Exception ex)
            {
                Console.WriteLine($"[DIAG] 读取异常: {ex}");
            }
            return 0;
        case "batch-raw":
            return BatchRaw(provider, Req(args, "--list"), Opt(args, "--out"), Opt(args, "--manifest"));
        case "batch-events":
            return BatchEvents(provider, Req(args, "--list"), Req(args, "--out"),
                               Opt(args, "--filter") ?? "Chinese",
                               Opt(args, "--manifest"));
        case "batch-lang-media":
            return BatchLangMedia(provider, Req(args, "--list"), Req(args, "--out"));
        case "list-keys":
            {
                var prefix = Arg(args, 1, "prefix");
                var suffix = Opt(args, "--suffix") ?? ".uasset";
                var outFile = Opt(args, "--out");
                var keys = provider.Files.Keys
                    .Where(k => k.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                    .Where(k => k.EndsWith(suffix, StringComparison.OrdinalIgnoreCase))
                    .OrderBy(k => k).ToList();
                if (outFile is not null)
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outFile))!);
                    File.WriteAllLines(outFile, keys, new System.Text.UTF8Encoding(false));
                }
                else
                {
                    foreach (var k in keys) Console.WriteLine(k);
                }
                Console.Error.WriteLine($"matched {keys.Count} keys");
                return 0;
            }
        case "dump-bulkmap":
            return DumpBulkMap(provider, Arg(args, 1, "packagePath"));
        case "dump-media":
            return DumpMedia(provider, Arg(args, 1, "packagePath"), Req(args, "--out"));
        case "dump-lang-media":
            return DumpLangMedia(provider, Arg(args, 1, "packagePath"), Req(args, "--out"));
        case "dump-prefetch":
            return DumpPrefetch(provider, Arg(args, 1, "packagePath"), Req(args, "--out"));
        case "raw":
            return Raw(provider, Arg(args, 1, "packagePath"), Req(args, "--out"));
        case "wem":
            return Wem(provider, Arg(args, 1, "packagePath"), Req(args, "--out"));
        case "info":
            return Info(provider, Arg(args, 1, "packagePath"));
        case "event":
            return Event(provider, Arg(args, 1, "eventPath"), Req(args, "--out"));
        default:
            throw new ArgumentException($"unknown command '{args[0]}'\n{Usage}");
    }
}
catch (Exception e)
{
    Console.Error.WriteLine($"ERROR: {e.Message}");
    return 1;
}

static DefaultFileProvider CreateProvider(string? extraDir)
{
    var paks = Env("PBZ_PAKS");
    var natives = Env("PBZ_NATIVES");
    Directory.CreateDirectory(natives);

    // 两个 native 库缺失时自动从上游下载（CUE4Parse 内置下载器）。
    // 下载失败才报错，并给出手动获取地址。
    var oodlePath = Path.Combine(natives, "oodle-data-shared.dll");
    var zlibPath = Path.Combine(natives, "zlib-ng2.dll");

    if (!File.Exists(oodlePath))
    {
        Console.Error.WriteLine($"[natives] 未找到 oodle-data-shared.dll，正在自动下载到 {natives} ...");
        if (!OodleHelper.DownloadOodleDll(ref oodlePath))
            throw new FileNotFoundException(
                "oodle-data-shared.dll 自动下载失败。请手动下载：\n" +
                "  https://github.com/WorkingRobot/OodleUE/releases/download/2026-06-04-1357  (clang-cl-x64-release.zip)\n" +
                $"解压后将 oodle-data-shared.dll 放到: {natives}");
        Console.Error.WriteLine("[natives] oodle 下载完成");
    }

    if (!File.Exists(zlibPath))
    {
        Console.Error.WriteLine($"[natives] 未找到 zlib-ng2.dll，正在自动下载到 {natives} ...");
        if (!ZlibHelper.DownloadDll(zlibPath))
            throw new FileNotFoundException(
                "zlib-ng2.dll 自动下载失败。请手动下载：\n" +
                "  https://github.com/NotOfficer/Zlib-ng.NET/releases/download/1.0.0/zlib-ng2.dll.gz\n" +
                $"解压后（去掉 .gz）将 zlib-ng2.dll 放到: {natives}");
        Console.Error.WriteLine("[natives] zlib 下载完成");
    }

    OodleHelper.Initialize(oodlePath);
    ZlibHelper.Initialize(zlibPath);

    var extras = extraDir is null ? Array.Empty<DirectoryInfo>() : new[] { new DirectoryInfo(extraDir) };
    var provider = new DefaultFileProvider(new DirectoryInfo(paks), extras, SearchOption.TopDirectoryOnly,
        new VersionContainer(EGame.GAME_PhantomBladeZero), StringComparer.OrdinalIgnoreCase);
    provider.Initialize();
    var key = File.ReadLines(Env("PBZ_AES")).Select(l => l.Trim()).First(l => l.Length > 0 && !l.StartsWith('#'));
    provider.SubmitKey(new FGuid(), new FAesKey(key));
    provider.PostMount();
    provider.MappingsContainer = new FileUsmapTypeMappingsProvider(Env("PBZ_USMAP"));
    return provider;
}

// 必须命中完整包名。Hurt、Hurt_Heavy_Mix 以及 VO_CN、VO_CN_Seq 是不同的包。
static string ExactFile(DefaultFileProvider p, string path, string extension = ".uasset")
{
    var key = path.EndsWith(extension, StringComparison.OrdinalIgnoreCase) ? path : path + extension;
    return p.Files.TryGetValue(key, out var file) ? file.Path
        : throw new FileNotFoundException($"no exact match: {key}");
}

static List<string> EventList(string listFile)
{
    var entries = File.ReadLines(listFile).Select(l => l.Trim()).Where(l => l.Length > 0 && !l.StartsWith('#'))
        .Select(l => l.EndsWith(".uasset", StringComparison.OrdinalIgnoreCase) ? l[..^7] : l)
        .Select(l => l.StartsWith("ProjectPBZ/", StringComparison.OrdinalIgnoreCase) ? l
            : $"ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/{l}")
        .Distinct(StringComparer.OrdinalIgnoreCase).ToList();
    if (entries.Count == 0) throw new InvalidDataException($"empty event list: {listFile}");
    return entries;
}

static int Raw(DefaultFileProvider p, string packagePath, string outDir)
{
    var hits = new[] { "", ".uasset", ".ubulk", ".uexp", ".uptnl" }
        .Select(suffix => packagePath + suffix).Where(p.Files.ContainsKey).ToList();
    if (hits.Count == 0) throw new FileNotFoundException($"no file matches {packagePath}");
    Directory.CreateDirectory(outDir);
    foreach (var key in hits)
    {
        var data = p.SaveAsset(key);
        var name = Path.Combine(outDir, key.Replace('/', '_'));
        File.WriteAllBytes(name, data);
        Console.WriteLine($"{data.Length,10}  {name}");
    }
    return 0;
}

static int BatchRaw(DefaultFileProvider p, string list, string? output, string? manifest)
{
    if (output is null && manifest is null) throw new ArgumentException("batch-raw requires --out or --manifest");
    var keys = File.ReadLines(list).Select(s => s.Trim()).Where(s => s.Length > 0 && !s.StartsWith('#'))
        .Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
    if (keys.Length == 0) throw new InvalidDataException($"empty list: {list}");
    if (output != null) Directory.CreateDirectory(output);
    using var report = manifest == null ? null : new StreamWriter(manifest, false, new UTF8Encoding(false));
    report?.WriteLine("path\tsize\tsha256\tcontainer");
    foreach (var key in keys)
    {
        var name = key.Replace('/', '_');
        if (name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 || !p.Files.TryGetValue(key, out var file))
            throw new FileNotFoundException($"no exact match: {key}");
        var data = p.SaveAsset(key);
        if (data.Length == 0 || data.Length != file.Size) throw new InvalidDataException($"incomplete read: {key}");
        if (output != null)
        {
            using var stream = new FileStream(Path.Combine(output, name), FileMode.CreateNew, FileAccess.Write);
            stream.Write(data);
        }
        if (report != null)
        {
            var digest = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(data));
            var container = (file as VfsEntry)?.Vfs.Name;
            report.WriteLine($"{key}\t{data.Length}\t{digest}\t{container}");
        }
    }
    Console.WriteLine($"batch-raw: {keys.Length} 个文件");
    return 0;
}

static int Wem(DefaultFileProvider p, string packagePath, string outDir)
{
    var bulkKey = ExactFile(p, packagePath, ".ubulk");
    var data = p.SaveAsset(bulkKey);
    Directory.CreateDirectory(outDir);

    // wem 就是 RIFF....WAVE 块；按出现顺序切，并记录每块的绝对偏移
    var magic = "RIFF"u8.ToArray();
    var wave = "WAVE"u8.ToArray();
    int idx = 0, count = 0;
    while (idx <= data.Length - 12)
    {
        if (data.AsSpan(idx, 4).SequenceEqual(magic) && data.AsSpan(idx + 8, 4).SequenceEqual(wave))
        {
            var riffLen = BitConverter.ToUInt32(data, idx + 4);
            var total = (int)riffLen + 8;
            if (idx + total > data.Length) break;
            var file = Path.Combine(outDir, $"{count:D3}_{idx:D8}.wem");
            File.WriteAllBytes(file, data.AsSpan(idx, total).ToArray());
            Console.WriteLine($"  #{count:D3} off={idx,-8} len={total,-7} -> {Path.GetFileName(file)}");
            idx += total;
            count++;
            continue;
        }
        idx++;
    }
    Console.WriteLine($"共切出 {count} 个 wem -> {Path.GetFullPath(outDir)}");
    return count > 0 ? 0 : 3;
}

// 用 CUE4Parse 的 WwiseProvider 解事件引用的音频。
// 关键区别：这能处理媒体存在共享库（VO_CN）的事件，而 wem 子命令只能切事件自带 ubulk。
static int InspectIndices(DefaultFileProvider p)
{
    var key = "ProjectPBZ/Content/Wwise/VO_CN.uasset";
    var pkg = p.LoadPackage(key);
    var lib = pkg.GetExports().OfType<UWwiseAssetLibrary>().FirstOrDefault();
    if (lib?.CookedData?.PackagedFiles == null) return 1;

    var dict = new Dictionary<uint, (long Offset, int Size)>();
    foreach (var pf in lib.CookedData.PackagedFiles)
    {
        if (pf.BulkData != null)
        {
            var fSource = pf.BulkData.GetType().GetField("_source", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
            if (fSource?.GetValue(pf.BulkData) is WwiseBulkDataSource bds)
            {
                dict[pf.Hash] = (bds.bulkData.Header.OffsetInFile, bds.bulkData.Header.ElementCount);
            }
        }
    }

    Console.WriteLine($"VO_CN: 成功解析 {dict.Count} 个媒体的物理 Offset/Size");
    using var sw = new StreamWriter(".tmp/vo_cn_offsets.csv");
    sw.WriteLine("Hash,Offset,Size");
    foreach (var (h, (off, sz)) in dict)
    {
        sw.WriteLine($"{h},{off},{sz}");
    }

    ExportEventOffsets(p, "ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Break.uasset", ".tmp/break_offsets.csv");
    ExportEventOffsets(p, "ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Charge_Release_Light.uasset", ".tmp/crl_offsets.csv");
    ExportEventOffsets(p, "ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Cough.uasset", ".tmp/cough_offsets.csv");
    ExportEventOffsets(p, "ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Charge_Long.uasset", ".tmp/charge_long_offsets.csv");
    ExportEventOffsets(p, "ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Burp_Short.uasset", ".tmp/burp_short_offsets.csv");
    ExportEventOffsets(p, "ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_Vo_Hun_Heavy_Release.uasset", ".tmp/heavy_release_offsets.csv");
    ExportEventOffsets(p, "ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Snort.uasset", ".tmp/snort_offsets.csv");
    ExportEventOffsets(p, "ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Burp.uasset", ".tmp/burp_offsets.csv");
    ExportEventOffsets(p, "ProjectPBZ/Content/Wwise/Events/VO/Int/Hun/Battle/SFX_Combat_VO_Hun_Stand.uasset", ".tmp/stand_offsets.csv");
    return 0;
}

static void ExportEventOffsets(DefaultFileProvider p, string key, string outCsv)
{
    var pkg = p.LoadPackage(key);
    var ev = pkg.GetExports().OfType<UAkAudioEvent>().FirstOrDefault();
    if (ev?.EventCookedData == null) return;

    var dict = new Dictionary<uint, (long Offset, int Size)>();
    foreach (var (lang, evData) in ev.EventCookedData.Value.EventLanguageMap)
    {
        if (!evData.HasValue) continue;
        foreach (var m in evData.Value.Media)
        {
            if (m.PackagedFile?.BulkData != null)
            {
                var fSource = m.PackagedFile.BulkData.GetType().GetField("_source", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
                if (fSource?.GetValue(m.PackagedFile.BulkData) is WwiseBulkDataSource bds)
                {
                    dict[m.PackagedFile.Hash] = (bds.bulkData.Header.OffsetInFile, bds.bulkData.Header.ElementCount);
                }
            }
        }
    }
    Console.WriteLine($"{Path.GetFileNameWithoutExtension(key)}: 解析 {dict.Count} 个媒体 Offset/Size");
    using var sw = new StreamWriter(outCsv);
    sw.WriteLine("Hash,Offset,Size");
    foreach (var (h, (off, sz)) in dict) sw.WriteLine($"{h},{off},{sz}");
}

static int DumpMedia(DefaultFileProvider p, string packagePath, string outCsv)
{
    var key = ExactFile(p, packagePath);

    var pkg = p.LoadPackage(key);
    var lib = pkg.GetExports().OfType<UWwiseAssetLibrary>().FirstOrDefault();
    if (lib?.CookedData?.PackagedFiles == null)
        throw new InvalidDataException($"no UWwiseAssetLibrary.PackagedFiles in {key}");

    var dict = new Dictionary<uint, (long Offset, int Size)>();
    foreach (var pf in lib.CookedData.PackagedFiles)
    {
        if (pf.BulkData == null) continue;
        var fSource = pf.BulkData.GetType().GetField("_source", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
        if (fSource?.GetValue(pf.BulkData) is WwiseBulkDataSource bds)
        {
            dict[pf.Hash] = (bds.bulkData.Header.OffsetInFile, bds.bulkData.Header.ElementCount);
        }
    }

    Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outCsv))!);
    using (var sw = new StreamWriter(outCsv, false, new System.Text.UTF8Encoding(false)))
    {
        sw.WriteLine("Hash,Offset,Size");
        foreach (var (h, (off, sz)) in dict) sw.WriteLine($"{h},{off},{sz}");
    }
    Console.WriteLine($"{Path.GetFileNameWithoutExtension(key)}: {dict.Count} 个媒体 -> {Path.GetFullPath(outCsv)}");
    return 0;
}

// 导出资源库每个媒体的 PrefetchSize（游戏先读的开头副本长度）与主流 Offset/Size，供打包器校验 Prefetch 副本。
static int DumpPrefetch(DefaultFileProvider p, string packagePath, string outCsv)
{
    var key = ExactFile(p, packagePath);
    var lib = p.LoadPackage(key).GetExports().OfType<UWwiseAssetLibrary>().FirstOrDefault();
    if (lib?.CookedData?.PackagedFiles == null)
        throw new InvalidDataException($"no UWwiseAssetLibrary.PackagedFiles in {key}");

    Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outCsv))!);
    int n = 0, withPf = 0;
    using (var sw = new StreamWriter(outCsv, false, new System.Text.UTF8Encoding(false)))
    {
        sw.WriteLine("Hash,PrefetchSize,bStreaming,Offset,Size");
        foreach (var pf in lib.CookedData.PackagedFiles)
        {
            long off = -1; int sz = -1;
            if (pf.BulkData != null)
            {
                var fSource = pf.BulkData.GetType().GetField("_source", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
                if (fSource?.GetValue(pf.BulkData) is WwiseBulkDataSource bds)
                {
                    off = bds.bulkData.Header.OffsetInFile;
                    sz = bds.bulkData.Header.ElementCount;
                }
            }
            sw.WriteLine($"{pf.Hash},{pf.PrefetchSize},{pf.bStreaming},{off},{sz}");
            n++; if (pf.PrefetchSize > 0) withPf++;
        }
    }
    Console.WriteLine($"{Path.GetFileNameWithoutExtension(key)}: {n} 个媒体，其中 PrefetchSize>0 的 {withPf} 个 -> {Path.GetFullPath(outCsv)}");
    return 0;
}

static int DumpLangMedia(DefaultFileProvider p, string eventPath, string outCsv)
{
    var key = ExactFile(p, eventPath);

    var package = p.LoadPackage(key);
    var ev = package.GetExports().OfType<UAkAudioEvent>().FirstOrDefault()
        ?? throw new InvalidDataException($"no UAkAudioEvent in {key}");

    // 与 ExtractAudioEventSounds 同一入口：UAkAudioEvent.EventCookedData
    var wwiseData = ev.EventCookedData;
    if (wwiseData is null) throw new InvalidDataException($"UAkAudioEvent.EventCookedData is null in {key}");

    var rows = new List<(string Lang, uint MediaId, uint Hash, long Offset, int Size, string Path)>();
    foreach (var kv in wwiseData.Value.EventLanguageMap)
    {
        var langObj = kv.Key;
        var evData = kv.Value;
        if (!evData.HasValue) continue;
        var langName = langObj.LanguageName.ToString();

        var mediaLists = new List<IEnumerable<FWwiseMediaCookedData>>
        {
            evData.Value.Media
        };
        foreach (var node in evData.Value.AudioNodes.Values)
            if (node is not null) mediaLists.Add(node.Media);
        foreach (var leaf in evData.Value.SwitchContainerLeaves)
            mediaLists.Add(leaf.Media);

        foreach (var list in mediaLists)
        {
            foreach (var m in list)
            {
                var pf = m.PackagedFile;
                if (pf is null) continue;
                long off = 0; int sz = 0;
                if (pf.BulkData is { } reader)
                {
                    var fSource = reader.GetType().GetField("_source", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
                    if (fSource?.GetValue(reader) is WwiseBulkDataSource bds)
                    {
                        off = bds.bulkData.Header.OffsetInFile;
                        sz = bds.bulkData.Header.ElementCount;
                    }
                }
                rows.Add((langName, m.MediaId, pf.Hash, off, sz, pf.PathName.ToString()));
            }
        }
    }

    if (rows.Count == 0) throw new InvalidDataException($"no media rows for {key}");

    Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outCsv))!);
    using (var sw = new StreamWriter(outCsv, false, new System.Text.UTF8Encoding(false)))
    {
        sw.WriteLine("Language,MediaId,Hash,Offset,Size,Path");
        foreach (var r in rows) sw.WriteLine($"{r.Lang},{r.MediaId},{r.Hash},{r.Offset},{r.Size},{r.Path}");
    }
    Console.WriteLine($"{Path.GetFileNameWithoutExtension(key)}: {rows.Count} 条（{rows.Select(r=>r.Lang).Distinct().Count()} 种语言） -> {Path.GetFullPath(outCsv)}");
    return 0;
}

static int DumpBulkMap(DefaultFileProvider p, string packagePath)
{
    var key = ExactFile(p, packagePath);

    var pkg = (IoPackage)p.LoadPackage(key);
    Console.WriteLine($"Package: {key}, BulkDataMap Count: {pkg.BulkDataMap?.Length ?? 0}");
    if (pkg.BulkDataMap != null)
    {
        for (int i = 0; i < Math.Min(10, pkg.BulkDataMap.Length); i++)
        {
            var e = pkg.BulkDataMap[i];
            Console.WriteLine($"  [{i:D4}] Offset={e.SerialOffset,10} Size={e.SerialSize,8} Flags=0x{e.Flags:X8}");
        }
    }
    return 0;
}

static int Event(DefaultFileProvider p, string eventPath, string outDir)
{
    var key = ExactFile(p, eventPath);

    var package = p.LoadPackage(key);
    var ev = package.GetExports().OfType<UAkAudioEvent>().FirstOrDefault()
        ?? throw new InvalidDataException($"no UAkAudioEvent in {key}");

    var gameDir = Path.GetDirectoryName(Env("PBZ_PAKS").TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)) ?? ".";
    var wwise = new WwiseProvider(p, gameDir);
    
    // 反射检查 _looseWemFilesLookup
    var fLoose = typeof(WwiseProvider).GetField("_looseWemFilesLookup", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
    var looseMap = fLoose?.GetValue(wwise) as System.Collections.IDictionary;
    Console.WriteLine($"[DIAG] 全局 Files 里的 .wem 数量 = {p.Files.Keys.Count(k => k.EndsWith(".wem", StringComparison.OrdinalIgnoreCase))}");
    Console.WriteLine($"[DIAG] _looseWemFilesLookup 总数 = {looseMap?.Count ?? 0}, 包含 28832546 = {looseMap?.Contains(28832546U) ?? false}");

    var sounds = wwise.ExtractAudioEventSounds(ev);
    if (sounds.Count == 0) throw new InvalidDataException($"no sounds extracted from {ev.Name}");

    Directory.CreateDirectory(outDir);
    var i = 0;
    foreach (var s in sounds)
    {
        var data = s.GetData();
        var name = Path.GetFileNameWithoutExtension(s.OutputPath);
        var file = Path.Combine(outDir, $"{i:D3}_{name}.{s.Extension.ToLowerInvariant()}");
        File.WriteAllBytes(file, data);
        Console.WriteLine($"  #{i:D3} {data.Length,8}  {Path.GetFileName(file)}");
        i++;
    }
    Console.WriteLine($"共 {sounds.Count} 条 -> {Path.GetFullPath(outDir)}");
    return 0;
}

static int BatchLangMedia(DefaultFileProvider p, string listFile, string outCsv)
{
    var entries = EventList(listFile);
    Console.WriteLine($"开始批量导出跨语言媒体映射，共 {entries.Count} 个事件...");

    var sb = new System.Text.StringBuilder();
    sb.AppendLine("event\tLanguage\tMediaId\tHash\tOffset\tSize");
    int okEvents = 0, noMedia = 0, rows = 0;
    var failed = new List<string>();

    foreach (var entry in entries)
    {
        var evName = Path.GetFileName(entry);
        try
        {
            var key = ExactFile(p, entry);
            var package = p.LoadPackage(key);
            var ev = package.GetExports().OfType<UAkAudioEvent>().FirstOrDefault();
            if (ev?.EventCookedData is null) throw new InvalidDataException($"no EventCookedData in {key}");

            int n = 0;
            foreach (var kv in ev.EventCookedData.Value.EventLanguageMap)
            {
                if (!kv.Value.HasValue) continue;
                var langName = kv.Key.LanguageName.ToString();
                var lists = new List<IEnumerable<FWwiseMediaCookedData>> { kv.Value.Value.Media };
                foreach (var node in kv.Value.Value.AudioNodes.Values)
                    if (node is not null) lists.Add(node.Media);
                foreach (var leaf in kv.Value.Value.SwitchContainerLeaves)
                    lists.Add(leaf.Media);

                foreach (var list in lists)
                {
                    foreach (var m in list)
                    {
                        var pf = m.PackagedFile;
                        if (pf is null) continue;
                        long off = 0; int sz = 0;
                        if (pf.BulkData is { } reader)
                        {
                            var fSource = reader.GetType().GetField("_source", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance);
                            if (fSource?.GetValue(reader) is WwiseBulkDataSource bds)
                            {
                                off = bds.bulkData.Header.OffsetInFile;
                                sz = bds.bulkData.Header.ElementCount;
                            }
                        }
                        sb.AppendLine($"{evName}\t{langName}\t{m.MediaId}\t{pf.Hash}\t{off}\t{sz}");
                        n++; rows++;
                    }
                }
            }
            // 过场索引会扫描不引用任何媒体的事件。这类事件可正常解析。
            if (n > 0) okEvents++; else noMedia++;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"  [错误] {evName}: {ex.Message}");
            failed.Add(entry);
        }
    }

    Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outCsv))!);
    File.WriteAllText(outCsv, sb.ToString(), new System.Text.UTF8Encoding(false));
    var missingFile = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(listFile)) ?? ".", "missing_lang_" + Path.GetFileName(listFile));
    File.WriteAllLines(missingFile, failed, new System.Text.UTF8Encoding(false));

    Console.WriteLine($"\n完成：事件 {entries.Count}，有媒体 {okEvents}，无媒体 {noMedia}，失败 {failed.Count}，媒体行 {rows}");
    Console.WriteLine($"输出: {Path.GetFullPath(outCsv)}");
    return failed.Count == 0 ? 0 : 1;
}

static int BatchEvents(DefaultFileProvider p, string listFile, string outBaseDir, string filter, string? manifestFile)
{
    var entries = EventList(listFile);
    Console.WriteLine($"开始批量提取 {entries.Count} 个事件...");
    Console.WriteLine($"语种筛选关键字: {filter}");

    var gameDir = Path.GetDirectoryName(Env("PBZ_PAKS").TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)) ?? ".";
    var wwise = new WwiseProvider(p, gameDir);

    // 探测模式：给了 --manifest 就只写清单（不落 wem 文件），用于批量统计槽位与容量
    var probeMode = !string.IsNullOrWhiteSpace(manifestFile);
    var manifest = probeMode ? new System.Text.StringBuilder() : null;
    manifest?.AppendLine("event\tindex\toutput_path\tsize\tsha256");

    int totalExtracted = 0, hitEvents = 0;
    var missing = new List<string>();

    foreach (var entry in entries)
    {
        var evName = Path.GetFileName(entry);
        try
        {
            var key = ExactFile(p, entry);
            var package = p.LoadPackage(key);
            var ev = package.GetExports().OfType<UAkAudioEvent>().FirstOrDefault()
                ?? throw new InvalidDataException($"no UAkAudioEvent in {key}");

            var sounds = wwise.ExtractAudioEventSounds(ev);
            DirectoryInfo? outDir = null;
            if (!probeMode)
            {
                outDir = Directory.CreateDirectory(Path.Combine(outBaseDir, evName, "orig_wem"));
            }

            int i = 0;
            foreach (var s in sounds)
            {
                if (filter.Length > 0 && !s.OutputPath.Contains(filter, StringComparison.OrdinalIgnoreCase)) continue;
                var name = Path.GetFileNameWithoutExtension(s.OutputPath);
                if (probeMode)
                {
                    var bytes = s.GetData();
                    var sha = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)).ToLowerInvariant();
                    manifest!.AppendLine($"{evName}\t{i}\t{s.OutputPath}\t{bytes.Length}\t{sha}");
                    totalExtracted++;
                    i++;
                    continue;
                }
                var data = s.GetData();
                var file = Path.Combine(outDir!.FullName, $"{i:D3}_{name}.{s.Extension.ToLowerInvariant()}");
                File.WriteAllBytes(file, data);
                i++;
                totalExtracted++;
            }
            if (i == 0) throw new InvalidDataException($"没有匹配媒体，筛选条件为 '{filter}'");
            hitEvents++;
            Console.WriteLine($"  [完成] {evName}: {i} 条");
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"  [错误] {evName}: {ex.Message}");
            missing.Add(entry);
        }
    }

    if (probeMode) File.WriteAllText(manifestFile!, manifest!.ToString(), new System.Text.UTF8Encoding(false));
    var missingFile = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(listFile)) ?? ".", "missing_" + Path.GetFileName(listFile));
    File.WriteAllLines(missingFile, missing, new System.Text.UTF8Encoding(false));

    Console.WriteLine($"\n全部批量完成：事件 {entries.Count}，命中 {hitEvents}，未命中 {missing.Count}，媒体 {totalExtracted} 条");
    if (probeMode) Console.WriteLine($"清单已写入: {Path.GetFullPath(manifestFile!)}");
    Console.WriteLine($"未命中列表: {Path.GetFullPath(missingFile)}");
    return missing.Count == 0 ? 0 : 1;
}

static int Info(DefaultFileProvider p, string packagePath)
{
    var bulkKey = packagePath.EndsWith(".ubulk", StringComparison.OrdinalIgnoreCase) ? packagePath : packagePath + ".ubulk";
    if (!p.Files.ContainsKey(bulkKey))
    {
        ExactFile(p, packagePath);
        Console.WriteLine("no ubulk (事件不含音频媒体)");
        return 0;
    }
    var b = p.SaveAsset(bulkKey);

    // 遍历顶层 chunk（BKHD / HIRC 各自成段，wem 是 RIFF，跳过）
    int i = 0, bank = 0;
    while (i <= b.Length - 8)
    {
        var tag = Encoding.ASCII.GetString(b, i, 4);
        if (tag is "BKHD" or "HIRC" or "DIDX" or "DATA" or "STMG")
        {
            var len = BitConverter.ToUInt32(b, i + 4);
            if (tag == "BKHD")
            {
                bank++;
                var ver = BitConverter.ToUInt32(b, i + 8);
                var id = BitConverter.ToUInt32(b, i + 12);
                var lang = BitConverter.ToUInt32(b, i + 16);
                Console.WriteLine($"BKHD #{bank} off={i} ver={ver} bankId={id} languageId={lang}");
            }
            else Console.WriteLine($"{tag} off={i} len={len}");
            i += 8 + (int)len;
            continue;
        }
        if (tag == "RIFF") { i += 12; continue; }
        i++;
    }
    return 0;
}

static string Arg(string[] a, int i, string name) =>
    i < a.Length && !a[i].StartsWith("--") ? a[i] : throw new ArgumentException($"missing <{name}>");

static string? Opt(string[] a, string flag)
{
    var i = Array.IndexOf(a, flag);
    return i >= 0 && i + 1 < a.Length ? a[i + 1] : null;
}

static string Req(string[] a, string flag) =>
    Opt(a, flag) ?? throw new ArgumentException($"missing {flag} <value>");

static string Env(string name) =>
    Environment.GetEnvironmentVariable(name) ?? throw new InvalidOperationException($"{name} unset (先执行 . .\\env.ps1)");
