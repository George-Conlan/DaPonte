// SolidWorks' automation (COM) for Da Ponte's SolidWorks driver (compiler/src/solidworks.dp), as solidworks.py drives
// it: compiled once by the .NET Framework's C# compiler, then run with a plan file the driver writes. It does only
// what needs SolidWorks itself; the driver works out everything else (each joint's sketch in its part's own frame,
// which parts are freed, mated and locked) and writes the report from what this prints, one "@@" line a fact.
// Every call goes through IDispatch by name, as pywin32's late binding makes it (a member is a method or a property
// alike), with by-reference arguments marked.
//
// Plan lines (fields separated by tabs; lengths in mm):
//   convert STEP OUT_FOLDER          import a STEP and save it natively in OUT_FOLDER
//   inst ID PART X Y Z               an assembly instance: its part and where its frame's origin is
//   sketch PART NAME OX OY OZ AX AY AZ RX RY RZ
//                                    a joint's 3D sketch in a part: the axis line through O along A, the reference line along R
//   unfix ID                         a component that moves
//   joint NAME TAG PARENT CHILD LIMITED MID HALF
//                                    mate the joint's axis lines and points; LIMITED: hold the reference lines' angle to HALF about MID
//   lock CHILD OTHER JOINT           lock another part of a link to its main part
//   drawing DXF TARGET SCALE         import the DXF's layouts (written for SolidWorks' import at 1:SCALE) as a drawing
//   sheet NAME W H A C XMIN YMIN XMAX YMAX
//                                    a sheet: its size, its scale A:C, the extent of its lines as drawn
//   text SHEET X Y WORDS             a text on sheet number SHEET (from 0), placed at X Y (mm, y up)
//   bands ASSEMBLY PICTURE           an FEA result's band STLs as coloured parts in one assembly, and a picture of it
//   stl PATH R G B CX CY CZ          a band's STL: its colour (0 to 1) and the centre of its box (mm), where
//                                    SolidWorks' import puts the mesh's origin
//   global EQUATION                  with convert: a global variable of the saved assembly or part ("width" = 30mm)
//   property SOURCE                  with convert: the file it was built from, as its "Da Ponte source" property
//   pull DOC DOC                     a document's global variables, its length unit and its "Da Ponte source"
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;

static class DaPonteSolidWorks
{
    static readonly CultureInfo C = CultureInfo.InvariantCulture;

    static void Say(string what) { Console.Out.WriteLine("@@" + what); Console.Out.Flush(); }

    static double Num(string s) { return double.Parse(s, C); }

    static string Full(string p) { return Path.GetFullPath(p).TrimEnd('\\', '/'); }

    // ---------------------------------------------------------------- late binding

    /// A member's value: a method called with the arguments, or a property read (what pywin32 does for `obj.Name`).
    static object Get(object obj, string name, params object[] args)
    {
        return obj.GetType().InvokeMember(name, BindingFlags.InvokeMethod | BindingFlags.GetProperty, null, obj, args);
    }

    /// A method with arguments passed by reference (their places in `byRef`): the arguments hold what came back.
    static object Call(object obj, string name, object[] args, params int[] byRef)
    {
        if (args.Length == 0) return obj.GetType().InvokeMember(name, BindingFlags.InvokeMethod, null, obj, args);
        var mod = new ParameterModifier(args.Length);
        foreach (int k in byRef) mod[k] = true;
        return obj.GetType().InvokeMember(name, BindingFlags.InvokeMethod, null, obj, args, new[] { mod }, null, null);
    }

    static void Set(object obj, string name, object value)
    {
        obj.GetType().InvokeMember(name, BindingFlags.SetProperty, null, obj, new[] { value });
    }

    static readonly object Nothing = new DispatchWrapper(null);  // an empty object argument (VT_DISPATCH, null)

    // ---------------------------------------------------------------- SolidWorks itself

    /// Whether a path is one of the targets or inside one.
    static bool Ours(string path, List<string> targets)
    {
        if (string.IsNullOrEmpty(path)) return false;
        string p = Full(path);
        foreach (string t in targets)
            if (string.Equals(p, t, StringComparison.OrdinalIgnoreCase) || p.StartsWith(t + "\\", StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    static List<object> Documents(object sw)
    {
        var docs = new List<object>();
        object d = Get(sw, "GetFirstDocument");
        while (d != null) { docs.Add(d); d = Get(d, "GetNext"); }
        return docs;
    }

    /// SolidWorks: its own hidden instance, or the user's when theirs is running (shared); in a shared one a
    /// document open at a path about to be written is an error, never closed under the user.
    static object Start(List<string> writes, out bool shared)
    {
        var before = new HashSet<int>(Process.GetProcessesByName("SLDWORKS").Select(p => p.Id));
        object sw = Activator.CreateInstance(Type.GetTypeFromProgID("SldWorks.Application"));
        try { shared = before.Contains(Convert.ToInt32(Get(sw, "GetProcessID"))); } catch (Exception) { shared = before.Count > 0; }
        // hidden and not the user's: one an earlier Da Ponte command started and left (no other Da Ponte command is using
        // it, as this one has the turn). Such a one can be stuck, taking nothing, so it is ended and a fresh one started
        if (shared && !(bool)Get(sw, "Visible") && !(bool)Get(sw, "UserControl"))
        {
            Gone(Convert.ToInt32(Get(sw, "GetProcessID")), 0);
            sw = Activator.CreateInstance(Type.GetTypeFromProgID("SldWorks.Application"));
            shared = false;
        }
        if (shared)
        {
            foreach (object doc in Documents(sw))
            {
                string path = (string)Get(doc, "GetPathName");
                if (Ours(path, writes))
                    throw new Exception(Path.GetFileName(path) + " is open in your SolidWorks, and Da Ponte is about to write it: close it there (your SolidWorks itself can stay open)");
            }
        }
        else
        {
            Set(sw, "Visible", false);
            Set(sw, "UserControl", false);
        }
        return sw;
    }

    /// Da Ponte's own hidden SolidWorks ended: given `wait` seconds to exit by itself, then stopped.
    static void Gone(int pid, int wait)
    {
        try
        {
            var p = Process.GetProcessById(pid);
            if (!p.WaitForExit(wait * 1000)) { p.Kill(); p.WaitForExit(30 * 1000); }
        }
        catch (Exception) { }  // already gone
    }

    static void CloseOurs(object sw, bool shared, List<string> writes)
    {
        try
        {
            if (!shared)
            {
                int pid = Convert.ToInt32(Get(sw, "GetProcessID"));
                Get(sw, "CloseAllDocuments", true);
                Get(sw, "ExitApp");
                Gone(pid, 60);  // the next command must not find it still going and take it for the user's
                return;
            }
            foreach (object doc in Documents(sw))
                if (Ours((string)Get(doc, "GetPathName"), writes)) Get(sw, "CloseDoc", Get(doc, "GetTitle"));
        }
        catch (Exception) { }  // SolidWorks may already be gone
    }

    /// SolidWorks holds one document of a name: when one named like `path` is open from another folder, it hands
    /// that one back. An error rather than the wrong document.
    static void Is(object model, string path)
    {
        string got = (string)Get(model, "GetPathName");
        if (!string.IsNullOrEmpty(got) && !string.Equals(Path.GetFullPath(got), Path.GetFullPath(path), StringComparison.OrdinalIgnoreCase))
            throw new Exception("SolidWorks already has a document named " + Path.GetFileName(got) + " open, from " + Path.GetDirectoryName(got) + ": close it there, then try again");
    }

    static void Save(object doc, string target)
    {
        if (File.Exists(target)) File.Delete(target);
        var args = new object[] { target, 0, 1, Nothing, 0, 0 };  // current version, silent
        bool ok = (bool)Call(Get(doc, "Extension"), "SaveAs", args, 4, 5);
        if (!ok || !File.Exists(target)) throw new Exception("SolidWorks could not save " + Path.GetFileName(target) + " (error " + args[4] + ")");
    }

    // ---------------------------------------------------------------- a STEP saved natively, with mates

    static string Stem(string componentName)
    {
        int dash = componentName.LastIndexOf('-');
        return dash >= 0 ? componentName.Substring(0, dash) : componentName;
    }

    /// The document's standard views set for a model whose Z is up (solidworks.py's z_up): what SolidWorks calls the
    /// bottom view looks along +Y with Z up, and that becomes the front.
    static void ZUp(object model)
    {
        try
        {
            Call(model, "ShowNamedView2", new object[] { "*Bottom", 6 });
            Call(Get(model, "Extension"), "UpdateStandardViews", new object[] { "*Front", 1 });
            Call(model, "ShowNamedView2", new object[] { "*Isometric", 7 });
            Call(model, "ViewZoomtofit2", new object[0]);
        }
        catch (Exception) { }  // a view SolidWorks would not set leaves the document as it imported it
    }

    static void ConvertStep(object sw, string step, string outDir, List<string[]> plan, List<string> ours)
    {
        object imp = Get(sw, "GetImportFileData", step);
        var load = new object[] { step, "r", imp, 0 };
        object model = Call(sw, "LoadFile4", load, 3);
        if (model == null) throw new Exception("SolidWorks could not open " + Path.GetFileName(step) + " (error " + load[3] + ")");
        bool isAsm = Convert.ToInt32(Get(model, "GetType")) == 2;
        Say("revision " + Get(sw, "RevisionNumber"));
        Say("errors " + load[3]);
        Say("kind " + (isAsm ? "assembly" : "part"));
        string stem = Path.GetFileNameWithoutExtension(step);
        string target;
        var comps = new List<Tuple<string, double[]>>();
        if (isAsm)
        {
            var saved = new HashSet<string>();
            foreach (object comp in (Get(model, "GetComponents", false) as object[]) ?? new object[0])
            {
                string cname = (string)Get(comp, "Name2");
                Say("component " + cname);
                object doc = Get(comp, "GetModelDoc2");
                if (doc == null) continue;
                string dpath = (string)Get(doc, "GetPathName");
                string name = !string.IsNullOrEmpty(dpath) ? Path.GetFileNameWithoutExtension(dpath) : Stem(cname);
                Say("part " + name);
                if (saved.Add(name))
                {
                    string t = Path.Combine(outDir, name + ".SLDPRT");
                    ZUp(doc);
                    Save(doc, t);
                    Say("wrote " + t);
                }
            }
            var named = plan.FirstOrDefault(l => l[0] == "document" && l.Length > 1);  // its package's name before its own
            target = Path.Combine(outDir, (named != null ? named[1] : stem) + ".SLDASM");
            foreach (object comp in (Get(model, "GetComponents", true) as object[]) ?? new object[0])
            {
                var data = (Array)Get(Get(comp, "Transform2"), "ArrayData");
                comps.Add(Tuple.Create((string)Get(comp, "Name2"), data.Cast<object>().Select(x => Convert.ToDouble(x)).ToArray()));
            }
        }
        else target = Path.Combine(outDir, stem + ".SLDPRT");
        ZUp(model);
        Save(model, target);
        Is(model, target);
        if (Tag(model, plan))  // SolidWorks takes global variables only once the imported document is saved
        {
            var again = new object[] { 1, 0, 0 };  // silent
            if (!(bool)Call(model, "Save3", again, 1, 2)) throw new Exception("SolidWorks could not save " + Path.GetFileName(target) + " (error " + again[1] + ")");
        }
        Say("wrote " + target);
        if (isAsm && plan.Any(l => l[0] == "joint"))
        {
            CloseOurs(sw, true, ours);  // only Da Ponte's own documents, before the mates reopen the assembly
            Mate(sw, target, outDir, plan, comps);
        }
    }

    /// The source's dimensions as the document's global variables (pull.dp), and the source's path as its
    /// "Da Ponte source" property.
    static bool Tag(object model, List<string[]> plan)
    {
        var props = plan.Where(l => l[0] == "property" && l.Length > 1).ToList();
        if (props.Count == 0) return false;
        object eq = Get(model, "GetEquationMgr");
        int added = 0;
        foreach (var l in plan.Where(l => l[0] == "global" && l.Length > 1))
        {
            if (Convert.ToInt32(Call(eq, "Add2", new object[] { -1, l[1], true })) >= 0) { added++; continue; }
            int close = l[1].IndexOf('"', 1);  // a name SolidWorks keeps for itself (sheet metal's "thickness"): "thickness_"
            if (close > 0 && Convert.ToInt32(Call(eq, "Add2", new object[] { -1, l[1].Substring(0, close) + "_" + l[1].Substring(close), true })) >= 0)
            {
                added++;
                Say("renamed " + l[1].Substring(1, close - 1));
            }
            else throw new Exception("SolidWorks took " + l[1] + " as no global variable (Tools > Equations refused it): close SolidWorks and build again");
        }
        foreach (var l in props)
            Call(Get(Get(model, "Extension"), "CustomPropertyManager", ""), "Add3", new object[] { "Da Ponte source", 30, l[1], 2 });  // text, replace
        if (added > 0) Say("globals " + added);
        return true;
    }

    /// A document's global variables, its length unit and the file it was built from, for `daponte pull`.
    static void Pull(object sw, string doc)
    {
        int kind = doc.EndsWith(".sldasm", StringComparison.OrdinalIgnoreCase) ? 2 : 1;
        var open = new object[] { doc, kind, 1, "", 0, 0 };  // silent
        object model = Call(sw, "OpenDoc6", open, 4, 5);
        if (model == null) throw new Exception("SolidWorks could not open " + Path.GetFileName(doc) + " (error " + open[4] + ")");
        Is(model, doc);
        object eq = Get(model, "GetEquationMgr");
        int n = Convert.ToInt32(Get(eq, "GetCount"));
        for (int i = 0; i < n; i++)
            if ((bool)Get(eq, "GlobalVariable", i)) Say("global " + (string)Get(eq, "Equation", i));
        Say("lengthunit " + Convert.ToInt32(Get(model, "LengthUnit")));
        object source = Call(Get(Get(model, "Extension"), "CustomPropertyManager", ""), "Get", new object[] { "Da Ponte source" });
        Say("source " + (source as string ?? ""));
    }

    /// A part's feature tree (one "@@feature NAME\tTYPE\tSIZES" a feature, sizes in mm), then its body saved as STEP
    /// (solidworks.feature_tree, roadmap item 191g).
    static void Tree(object sw, string doc, string step)
    {
        var open = new object[] { doc, 1, 1, "", 0, 0 };  // a part, silent
        object model = Call(sw, "OpenDoc6", open, 4, 5);
        if (model == null) throw new Exception("SolidWorks could not open " + Path.GetFileName(doc) + " (error " + open[4] + ")");
        Is(model, doc);
        object f = Get(model, "FirstFeature");
        while (f != null)
        {
            var sizes = new List<string>();
            object d = Get(f, "GetFirstDisplayDimension");
            while (d != null)
            {
                object dim = Get(d, "GetDimension2", 0);
                sizes.Add((Convert.ToDouble(Get(dim, "SystemValue")) * 1000).ToString("R", C));
                d = Get(f, "GetNextDisplayDimension", d);
            }
            Say("feature " + (string)Get(f, "Name") + "\t" + (string)Get(f, "GetTypeName2") + "\t" + string.Join(" ", sizes));
            f = Get(f, "GetNextFeature");
        }
        Directory.CreateDirectory(Path.GetDirectoryName(step));
        if (File.Exists(step)) File.Delete(step);
        Save(model, step);
        Say("step " + step);
    }

    /// The SolidWorks component that is an instance: of the instance's part, placed where the instance is.
    static string ComponentOf(string part, double[] at, List<Tuple<string, double[]>> comps)
    {
        string best = "";
        double gap = double.PositiveInfinity;
        foreach (var c in comps)
        {
            if (Stem(c.Item1) != part) continue;
            double d = 0;
            for (int k = 0; k < 3; k++) d += Math.Pow(c.Item2[9 + k] * 1000 - at[k], 2);
            if (d < gap) { best = c.Item1; gap = d; }
        }
        return best;
    }

    static void Mate(object sw, string asmPath, string outDir, List<string[]> plan, List<Tuple<string, double[]>> comps)
    {
        int mates = 0;
        var errors = new List<string>();
        // 1. each joint's sketches, in the parts they are drawn in, in the order the plan gives them
        foreach (var part in plan.Where(l => l[0] == "sketch").Select(l => l[1]).Distinct().ToList())
        {
            object doc = Call(sw, "OpenDoc6", new object[] { Path.Combine(outDir, part + ".SLDPRT"), 1, 0, "", 0, 0 }, 4, 5);
            if (doc == null) { errors.Add("could not open " + part); continue; }
            foreach (var s in plan.Where(l => l[0] == "sketch" && l[1] == part))
            {
                Get(doc, "ClearSelection2", true);  // else the last sketch, still selected, is reopened instead of a new one
                object sm = Get(doc, "SketchManager");
                Get(sm, "Insert3DSketch", true);
                double x = Num(s[3]) / 1000, y = Num(s[4]) / 1000, z = Num(s[5]) / 1000;
                double ax = Num(s[6]) * 0.01, ay = Num(s[7]) * 0.01, az = Num(s[8]) * 0.01;  // a 20 mm line along the axis, centred on the joint
                object line = Get(sm, "CreateLine", x - ax, y - ay, z - az, x + ax, y + ay, z + az);
                Set(line, "ConstructionGeometry", true);
                double rx = Num(s[9]) * 0.012, ry = Num(s[10]) * 0.012, rz = Num(s[11]) * 0.012;  // 12 mm from the joint, square to the axis
                object reference = Get(sm, "CreateLine", x, y, z, x + rx, y + ry, z + rz);
                Set(reference, "ConstructionGeometry", true);
                Get(sm, "Insert3DSketch", true);
                Set(Get(doc, "FeatureByPositionReverse", 0), "Name", s[2]);
            }
            Call(doc, "Save3", new object[] { 1, 0, 0 }, 1, 2);
            Get(sw, "CloseDoc", Get(doc, "GetTitle"));
        }
        // 2. the assembly: free the jointed parts, mate each joint's two lines and their end points, lock the rest
        object m = Call(sw, "OpenDoc6", new object[] { asmPath, 2, 0, "", 0, 0 }, 4, 5);
        Get(m, "ForceRebuild3", false);
        object ext = Get(m, "Extension");
        string top = Path.GetFileNameWithoutExtension(asmPath);
        var comp = new Dictionary<string, string>();
        foreach (var l in plan.Where(l => l[0] == "inst"))
            comp[l[1]] = ComponentOf(l[2], new[] { Num(l[3]), Num(l[4]), Num(l[5]) }, comps);
        Func<string[][], bool> select = items =>
        {
            Get(m, "ClearSelection2", true);
            bool ok = true;
            for (int k = 0; k < items.Length; k++)
                ok = (bool)Get(ext, "SelectByID2", items[k][0], items[k][1], 0.0, 0.0, 0.0, k > 0, items[k][1] != "COMPONENT" ? 1 : 0, Nothing, 0) && ok;
            return ok;
        };
        Func<int, double, double, double, bool> mate = (kind, angle, lo, hi) =>
            Call(m, "AddMate5", new object[] { kind, 2, false, 0.0, 0.0, 0.0, 0.0, 0.0, angle, hi, lo, false, false, 0, 0 }, 14) != null;
        foreach (var l in plan.Where(l => l[0] == "unfix"))
            if (select(new[] { new[] { comp[l[1]] + "@" + top, "COMPONENT" } })) Get(m, "UnFixComponent");
        foreach (var j in plan.Where(l => l[0] == "joint"))
        {
            string name = j[1], t = j[2], a = comp[j[3]], b = comp[j[4]];
            bool ok = select(new[] { new[] { "Line1@" + t + "@" + a + "@" + top, "EXTSKETCHSEGMENT" }, new[] { "Line1@" + t + "@" + b + "@" + top, "EXTSKETCHSEGMENT" } })
                      && mate(0, 0.0, 0.0, 0.0);
            ok = ok && select(new[] { new[] { "Point1@" + t + "@" + a + "@" + top, "EXTSKETCHPOINT" }, new[] { "Point1@" + t + "@" + b + "@" + top, "EXTSKETCHPOINT" } })
                 && mate(0, 0.0, 0.0, 0.0);
            if (ok) mates += 2; else errors.Add(name);
            if (j[5] == "1")
            {
                if (select(new[] { new[] { "Line2@" + t + "@" + a + "@" + top, "EXTSKETCHSEGMENT" }, new[] { "Line2@" + t + "@" + b + "@" + top, "EXTSKETCHSEGMENT" } })
                    && mate(6, Num(j[6]), 0.0, Num(j[7]))) mates += 1;
                else errors.Add(name + " range");
            }
            foreach (var k in plan.Where(l => l[0] == "lock" && l[3] == name))
            {
                if (select(new[] { new[] { b + "@" + top, "COMPONENT" }, new[] { comp[k[2]] + "@" + top, "COMPONENT" } }) && mate(16, 0.0, 0.0, 0.0)) mates += 1;
                else errors.Add(k[2] + " to " + name);
            }
        }
        Get(m, "ForceRebuild3", false);
        // every mate SolidWorks could satisfy, or the ones it could not, by name
        object f = Get(m, "FirstFeature");
        while (f != null)
        {
            if ((string)Get(f, "GetTypeName2") == "MateGroup")
            {
                object sub = Get(f, "GetFirstSubFeature");
                while (sub != null)
                {
                    int code = Convert.ToInt32(Call(sub, "GetErrorCode2", new object[] { false }, 0));
                    if (code != 0) errors.Add(Get(sub, "Name") + " (SolidWorks error " + code + ")");
                    sub = Get(sub, "GetNextSubFeature");
                }
            }
            f = Get(f, "GetNextFeature");
        }
        Call(m, "Save3", new object[] { 1, 0, 0 }, 1, 2);
        Say("mates " + mates);
        foreach (string x in errors) Say("not_mated " + x);
    }

    // ---------------------------------------------------------------- a drawing from Da Ponte's sheets (DXF layouts)

    const double Near = 0.5;  // mm

    class Sheet { public string Name; public double W, H, A, Cs; public double[] Extent; public List<Tuple<string, double, double>> Texts = new List<Tuple<string, double, double>>(); }

    /// Words as compared: DXF's %%c %%p %%d and SolidWorks' own symbols for ⌀ ± ° read alike.
    static string Plain(string s)
    {
        foreach (var p in new[] { new[] { "%%c", "⌀" }, new[] { "%%p", "±" }, new[] { "%%d", "°" }, new[] { "<MOD-DIAM>", "⌀" }, new[] { "<MOD-PM>", "±" },
                                  new[] { "<MOD-DEG>", "°" }, new[] { "Ø", "⌀" }, new[] { "ø", "⌀" } })
            s = s.Replace(p[0], p[1]);
        return string.Join(" ", s.Split((char[])null, StringSplitOptions.RemoveEmptyEntries));
    }

    static string Box(double[] b)
    {
        return "(" + b[0].ToString("F1", C) + ", " + b[1].ToString("F1", C) + ")-(" + b[2].ToString("F1", C) + ", " + b[3].ToString("F1", C) + ")";
    }

    /// The DXF's layouts imported as the sheets of a new drawing, each set to its drawing's scale and checked
    /// against what Da Ponte drew (size, scale, the extent of its lines, each note's words where they were placed),
    /// then saved. When SolidWorks imports at a scale other than the one the DXF was written for, it says which
    /// ("@@rescale") and the driver writes the DXF again for it.
    static void Drawing(object sw, string dxf, string target, double imported, List<string[]> plan)
    {
        var sheets = new List<Sheet>();
        foreach (var l in plan.Where(l => l[0] == "sheet"))
            sheets.Add(new Sheet { Name = l[1], W = Num(l[2]), H = Num(l[3]), A = Num(l[4]), Cs = Num(l[5]), Extent = new[] { Num(l[6]), Num(l[7]), Num(l[8]), Num(l[9]) } });
        foreach (var l in plan.Where(l => l[0] == "text"))
            sheets[int.Parse(l[1], C)].Texts.Add(Tuple.Create(l[4], Num(l[2]), Num(l[3])));
        var names = sheets.Select(s => s.Name).ToList();
        object imp = Get(sw, "GetImportFileData", dxf);
        if (imp == null) throw new Exception("SolidWorks cannot import " + Path.GetFileName(dxf));
        imp.GetType().InvokeMember("[DISPID=1]", BindingFlags.SetProperty, null, imp, new object[] { "Model", 0 });  // model space (empty) not imported
        foreach (string n in names)
            imp.GetType().InvokeMember("[DISPID=1]", BindingFlags.SetProperty, null, imp, new object[] { n, 1 });  // each layout a sheet of a new drawing
        var load = new object[] { dxf, "r", imp, 0 };
        object doc = Call(sw, "LoadFile4", load, 3);
        if (doc == null || Convert.ToInt32(Get(doc, "GetType")) != 3)
            throw new Exception("SolidWorks could not open " + Path.GetFileName(dxf) + " as a drawing (error " + load[3] + ")");
        var got = ((Get(doc, "GetSheetNames") as Array) ?? new object[0]).Cast<object>().Select(x => (string)x).ToList();
        if (!got.SequenceEqual(names))
            throw new Exception("SolidWorks made the sheets [" + string.Join(", ", got.Select(x => "'" + x + "'")) + "], not [" + string.Join(", ", names.Select(x => "'" + x + "'")) + "]");
        var props = ((Array)Get(Get(doc, "GetCurrentSheet"), "GetProperties2")).Cast<object>().Select(x => Convert.ToDouble(x)).ToArray();
        double took = props[3] / props[2];
        if (Environment.GetEnvironmentVariable("DAPONTE_SW_TRACE") == "1") Console.Error.WriteLine("props " + string.Join(" ", props.Select(x => x.ToString("R", C))));
        if (Math.Abs(took - imported) >= 1e-9)
        {
            Get(sw, "CloseDoc", Get(doc, "GetTitle"));
            Say("rescale " + took.ToString("R", C));
            return;
        }
        Say("revision " + Get(sw, "RevisionNumber"));
        foreach (var s in sheets) TakeSheet(doc, s);
        Get(doc, "ActivateSheet", names[0]);
        Save(doc, target);
        Say("wrote " + target);
    }

    static void TakeSheet(object doc, Sheet page)
    {
        Get(doc, "ActivateSheet", page.Name);
        object sheet = Get(doc, "GetCurrentSheet");
        var props = ((Array)Get(sheet, "GetProperties2")).Cast<object>().Select(x => Convert.ToDouble(x)).ToArray();
        double w = props[5] * 1000, h = props[6] * 1000;
        if (Math.Abs(w - page.W) > 0.5 || Math.Abs(h - page.H) > 0.5)
            throw new Exception("sheet " + page.Name + ": SolidWorks made it " + w.ToString("R", C) + " x " + h.ToString("R", C) + " mm, not " + page.W.ToString("R", C) + " x " + page.H.ToString("R", C));
        double a = page.A, c = page.Cs;
        Get(sheet, "SetScale", a, c, true, false);
        props = ((Array)Get(sheet, "GetProperties2")).Cast<object>().Select(x => Convert.ToDouble(x)).ToArray();
        if (props[2] != a || props[3] != c)
            throw new Exception("sheet " + page.Name + ": SolidWorks kept the scale " + props[2].ToString("R", C) + ":" + props[3].ToString("R", C) + ", not " + a + ":" + c);
        object view = Get(doc, "GetFirstView");  // the sheet itself
        var all = ((Get(Get(view, "GetSketch"), "GetLines2", 1) as Array) ?? new double[0]).Cast<object>().Select(x => Convert.ToDouble(x)).ToArray();
        var xs = new List<double>();
        var ys = new List<double>();
        for (int k = 0; k + 12 <= all.Length; k += 12)  // 12 numbers a line: an id, ..., its ends at 6..11 (metres); unused records are all zero
        {
            if (all[k] == 0) continue;
            xs.Add(all[k + 6] * 1000 * a / c); xs.Add(all[k + 9] * 1000 * a / c);
            ys.Add(all[k + 7] * 1000 * a / c); ys.Add(all[k + 10] * 1000 * a / c);
        }
        double[] have = xs.Count > 0 ? new[] { xs.Min(), ys.Min(), xs.Max(), ys.Max() } : new[] { 0.0, 0.0, 0.0, 0.0 };
        if (Enumerable.Range(0, 4).Max(k => Math.Abs(have[k] - page.Extent[k])) > Near)
            throw new Exception("sheet " + page.Name + ": its lines span " + Box(have) + " mm at " + a + ":" + c + ", drawn at " + Box(page.Extent));
        var notes = new List<Tuple<string, double[]>>();
        object note = Get(view, "GetFirstNote");
        while (note != null)
        {
            var e = ((Get(note, "GetExtent") as Array) ?? new double[6]).Cast<object>().Select(x => Convert.ToDouble(x)).ToArray();
            notes.Add(Tuple.Create((string)Get(note, "GetText"), new[] { e[0] * 1000, e[1] * 1000, e[3] * 1000, e[4] * 1000 }));
            note = Get(note, "GetNext");
        }
        var left = new List<Tuple<string, double[]>>(notes);
        var missing = new List<string>();
        foreach (var t in page.Texts)
        {
            string words = Plain(t.Item1);
            Func<Tuple<string, double[]>, double> off = n =>
                Math.Sqrt(Math.Pow(Math.Max(Math.Max(n.Item2[0] - t.Item2, 0), t.Item2 - n.Item2[2]), 2) + Math.Pow(Math.Max(Math.Max(n.Item2[1] - t.Item3, 0), t.Item3 - n.Item2[3]), 2));
            var best = left.Where(n => Plain(n.Item1) == words).OrderBy(off).FirstOrDefault();
            if (best == null || off(best) > Near) missing.Add(t.Item1);
            else left.Remove(best);
        }
        if (missing.Count > 0 || notes.Count != page.Texts.Count)
            throw new Exception("sheet " + page.Name + ": " + notes.Count + " notes in SolidWorks for " + page.Texts.Count + " texts"
                                + (missing.Count > 0 ? "; not found where drawn: " + string.Join(", ", missing.Take(5).Select(m => "'" + m + "'")) : ""));
        Say("sheet " + page.Name + "\t" + Math.Round(w, 1).ToString("R", C) + "\t" + Math.Round(h, 1).ToString("R", C) + "\t" + notes.Count);
    }

    // ---------------------------------------------------------------- an FEA result as coloured bands

    /// Each STL imported as a part, coloured and saved beside it, then all placed in a new assembly where they were
    /// (the import re-centred each mesh on its box), turned to an isometric view and saved, with a picture.
    static void Bands(object sw, string asmPath, string picture, List<string[]> plan)
    {
        var parts = new List<Tuple<string, double[]>>();
        foreach (string[] line in plan.Where(l => l[0] == "stl"))
        {
            string stl = Path.GetFullPath(line[1]);
            object data = Get(sw, "GetImportFileData", stl);
            var load = new object[] { stl, "r", data ?? Nothing, 0 };
            object doc = Call(sw, "LoadFile4", load, 3);
            if (doc == null) throw new Exception("SolidWorks could not import " + Path.GetFileName(stl) + " (error " + load[3] + ")");
            double[] vals = ((Array)Get(doc, "MaterialPropertyValues")).Cast<object>().Select(x => Convert.ToDouble(x, C)).ToArray();
            vals[0] = Num(line[2]); vals[1] = Num(line[3]); vals[2] = Num(line[4]);
            Set(doc, "MaterialPropertyValues", vals);
            string target = Path.ChangeExtension(stl, ".SLDPRT");
            Save(doc, target);
            Get(sw, "CloseDoc", Get(doc, "GetTitle"));
            parts.Add(Tuple.Create(target, new[] { Num(line[5]), Num(line[6]), Num(line[7]) }));
            Say("wrote " + target);
        }
        string template = (string)Get(sw, "GetUserPreferenceStringValue", 9);  // swDefaultTemplateAssembly
        object asm = Get(sw, "NewDocument", template, 0, 0, 0);
        if (asm == null) throw new Exception("SolidWorks could not start a new assembly (no default assembly template?)");
        foreach (var p in parts)  // each part's mesh was re-centred on import: put the centre back, in m
        {
            Call(sw, "OpenDoc6", new object[] { p.Item1, 1, 1, "", 0, 0 }, 4, 5);
            object comp = Get(asm, "AddComponent5", p.Item1, 0, "", false, "", p.Item2[0] / 1000, p.Item2[1] / 1000, p.Item2[2] / 1000);
            if (comp == null) throw new Exception("SolidWorks could not place " + Path.GetFileName(p.Item1) + " in the assembly");
            Get(sw, "CloseDoc", Path.GetFileName(p.Item1));
        }
        // Da Ponte's models are Z-up, SolidWorks' named views Y-up: from the front view, tip Z up (seen from -Y), then
        // turn and tilt to an isometric view from the front, right and above
        Get(asm, "ShowNamedView2", "*Front", 1);
        object view = Get(asm, "ActiveView");
        Get(view, "RotateAboutCenter", -Math.PI / 2, 0.0);
        Get(view, "RotateAboutCenter", 0.0, -Math.PI / 4);
        Get(view, "RotateAboutCenter", Math.Atan(1 / Math.Sqrt(2)), 0.0);
        Get(asm, "ViewZoomtofit2");
        Get(asm, "ViewDisplayShaded");
        Save(asm, asmPath);
        Say("wrote " + asmPath);
        var shot = new object[] { picture, 0, 1, Nothing, 0, 0 };
        if ((bool)Call(Get(asm, "Extension"), "SaveAs", shot, 4, 5)) Say("wrote " + picture);
    }

    // ---------------------------------------------------------------- main

    [STAThread]
    static int Main(string[] args)
    {
        // one Da Ponte command drives SolidWorks at a time (the Python driver takes the same mutex: solidworks.py)
        using (var turn = new System.Threading.Mutex(false, @"Local\DaPonteSolidWorks"))
        {
            try { turn.WaitOne(); } catch (System.Threading.AbandonedMutexException) { }
            try { return Driven(args); } finally { turn.ReleaseMutex(); }
        }
    }

    static int Driven(string[] args)
    {
        var plan = File.ReadAllLines(args[0]).Where(l => l.Length > 0).Select(l => l.Split('\t')).ToList();
        string[] head = plan[0];
        head[1] = Path.GetFullPath(head[1]);
        head[2] = Path.GetFullPath(head[2]);
        var ours = head[0] == "bands" ? new List<string> { Full(Path.GetDirectoryName(head[1])) } : new List<string> { Full(head[1]), Full(head[2]) };
        object sw = null;
        bool shared = false;
        try
        {
            sw = Start(ours, out shared);
            if (head[0] == "convert")
            {
                Directory.CreateDirectory(head[2]);
                ConvertStep(sw, head[1], head[2], plan, ours);
            }
            else if (head[0] == "pull")
            {
                Pull(sw, head[1]);
            }
            else if (head[0] == "tree")
            {
                Tree(sw, head[1], head[2]);
            }
            else if (head[0] == "bands")
            {
                Bands(sw, head[1], head[2], plan);
            }
            else if (head[0] == "drawing")
            {
                Directory.CreateDirectory(Path.GetDirectoryName(head[2]));
                Drawing(sw, head[1], head[2], Num(head[3]), plan);
            }
            return 0;
        }
        catch (Exception ex)
        {
            Exception why = ex is TargetInvocationException && ex.InnerException != null ? ex.InnerException : ex;
            Say("fail " + why.Message.Replace("\r", " ").Replace("\n", " "));
            if (Environment.GetEnvironmentVariable("DAPONTE_SW_TRACE") == "1") Console.Error.WriteLine(ex.ToString());
            return 1;
        }
        finally
        {
            if (sw != null) CloseOurs(sw, shared, ours);
        }
    }
}
