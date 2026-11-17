// Standalone SW 2024 COM client. No add-in, no xCAD, no interop redistribution.
// API lengths: metres; input: mm. Run under a logged-in Windows desktop user.
using System.Security.Cryptography;
using System.Text.Json.Nodes;

class Program
{
    static dynamic app;
    static JsonObject input, config;
    static string source, destination;
    static bool ownsDestination;
    static readonly List<object> events = new();
    static readonly Dictionary<string, string> paths = new();
    static double N(JsonNode n, string key) => n[key].GetValue<double>();
    static string S(JsonNode n, string key) => n[key].GetValue<string>();
    static void Need(bool yes, string message) { if (!yes) throw new InvalidOperationException(message); }
    static dynamic Present(dynamic value, string context)
    { Need(value != null, context + " returned null"); return value; }
    static void Log(string operation, object data) { events.Add(new { operation, data }); Console.WriteLine(operation + ": " + System.Text.Json.JsonSerializer.Serialize(data)); }

    [STAThread]
    static int Main(string[] args)
    {
        try
        {
            Need(args.Length >= 2, "Usage: Cooler build.json --validate-input | Cooler build.json config.json NEW-output-directory");
            source = Path.GetDirectoryName(Path.GetFullPath(args[0]));
            input = JsonNode.Parse(File.ReadAllText(args[0])).AsObject();
            Need((N(input, "schema") == 1 || N(input,"schema")==2) && S(input, "unit") == "mm", "Unsupported schema/units");
            if (N(input,"schema")==2)
            {
                byte[] receipt=File.ReadAllBytes(Path.Combine(source,"validation.json"));
                Need(Convert.ToHexString(SHA256.HashData(receipt)).Equals(S(input,"validation_sha256"),StringComparison.OrdinalIgnoreCase),"Validation receipt SHA mismatch");
                JsonNode validation=JsonNode.Parse(receipt);
                Need(S(validation,"status")=="PASS" && S(validation,"spec_sha256")==S(input,"spec_sha256") && S(validation,"source_sha256")==S(input,"source_sha256"),"Stale or unsuccessful geometry validation receipt");
            }
            foreach (var d in input["native_parts"].AsArray())
            {
                string reference = Path.Combine(source, S(d, "reference_step"));
                Need(File.Exists(reference), "Missing reference: " + reference);
                Need(Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(reference))).Equals(S(d, "reference_sha256"), StringComparison.OrdinalIgnoreCase), "Reference SHA mismatch: " + reference);
            }
            if (args[1] == "--validate-input") { Log("input-contract-only", new { parts = input["native_parts"].AsArray().Count, instances = input["instances"].AsArray().Count, solidworks = "NOT EXECUTED" }); return 0; }
            Need(args.Length == 3, "Specify config and a new output directory");
            Need(OperatingSystem.IsWindows(), "SolidWorks integration requires Windows, no mock fallback");
            config = JsonNode.Parse(File.ReadAllText(args[1])).AsObject();
            foreach (string key in new[] { "part_template", "assembly_template", "drawing_template", "bom_template" })
                Need(File.Exists(S(config, key)), "Missing " + key + ": " + S(config, key));
            destination = Path.GetFullPath(args[2]);
            Need(!Directory.Exists(destination), "Refusing existing output directory: " + destination);
            Directory.CreateDirectory(destination);
            ownsDestination = true;
            var type = Type.GetTypeFromProgID("SldWorks.Application.32", true);
            app = Present(Activator.CreateInstance(type), "SW 2024 COM activation");
            app.Visible = true;
            string revision = app.RevisionNumber();
            Need(revision.StartsWith("32."), "Expected SW 2024 revision 32.x, found " + revision);
            Log("SolidWorks", new { revision, spec_sha256 = S(input, "spec_sha256") });
            foreach (var d in input["native_parts"].AsArray()) MakePart(d);
            MakeAssembly();
            MakeDrawing();
            File.WriteAllText(Path.Combine(destination, "solidworks-result.json"), System.Text.Json.JsonSerializer.Serialize(new { status = "API_PASS", revision, spec_sha256 = S(input, "spec_sha256"), events }, new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
            return 0;
        }
        catch (Exception exc)
        {
            Console.Error.WriteLine(exc);
            if (ownsDestination && destination != null && Directory.Exists(destination))
                File.WriteAllText(Path.Combine(destination, "solidworks-result.json"), System.Text.Json.JsonSerializer.Serialize(new { status = "FAIL", error = exc.ToString(), events }, new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
            return 1;
        }
        // Do not close the user's running session or change global SW preferences.
    }

    static dynamic New(string template, int type)
    { return Present(app.NewDocument(S(config, template), type == 3 ? 11 : 0, 1.189, .841), "NewDocument " + template); }
    static void Activate(dynamic doc)
    {
        int error = 0;
        Present(app.ActivateDoc3((string)doc.GetTitle(), false, 0, ref error), "ActivateDoc3");
        Need(error == 0, "ActivateDoc3 error " + error);
    }
    static dynamic Open(string path, int type)
    {
        int errors = 0, warnings = 0;
        dynamic doc = Present(app.OpenDoc6(path, type, 1, "", ref errors, ref warnings), "OpenDoc6 " + path);
        Need(string.Equals(Path.GetFullPath((string)doc.GetPathName()), Path.GetFullPath(path), StringComparison.OrdinalIgnoreCase), "Opened an unexpected document path");
        Log("open", new { path, errors, warnings }); Need(errors == 0, "Open failed: " + errors); Activate(doc); return doc;
    }
    static void Save(dynamic doc, string path)
    {
        Activate(doc); doc.ClearSelection2(true);
        int errors = 0, warnings = 0;
        bool ok = doc.Extension.SaveAs3(path, 0, 1, null, null, ref errors, ref warnings);
        Log("save", new { path, ok, errors, warnings });
        Need(ok && errors == 0 && File.Exists(path) && new FileInfo(path).Length > 100, "Save/export failed: " + path);
    }
    static void Rebuild(dynamic doc)
    {
        Need((bool)doc.EditRebuild3(), "EditRebuild3 failed: " + (string)doc.GetTitle());
        dynamic f = doc.FirstFeature();
        while (f != null)
        {
            bool warning = false; int code = f.GetErrorCode2(ref warning);
            Need(code == 0, "Feature " + (string)f.Name + " error/warning " + code);
            dynamic sub = f.GetFirstSubFeature();
            while (sub != null) { code = sub.GetErrorCode2(ref warning); Need(code == 0, "Subfeature rebuild error: " + code); sub = sub.GetNextSubFeature(); }
            f = f.GetNextFeature();
        }
    }
    static dynamic Sketch(dynamic doc, int plane)
    {
        doc.ClearSelection2(true);
        dynamic feature = doc.FirstFeature(); int index = 0;
        while (feature != null)
        {
            if ((string)feature.GetTypeName2() == "RefPlane")
            { if (index++ == plane) break; }
            feature = feature.GetNextFeature();
        }
        Present(feature, "standard template plane " + plane); Need((bool)feature.Select2(false, 0), "Select plane failed");
        doc.SketchManager.InsertSketch(true);
        return Present(doc.SketchManager.ActiveSketch, "ActiveSketch");
    }
    static double[] ToSketch(dynamic sketch, double x, double y, double z)
    {
        dynamic point = app.GetMathUtility().CreatePoint(new double[] { x / 1000, y / 1000, z / 1000 });
        return (double[])point.MultiplyTransform(sketch.ModelToSketchTransform).ArrayData;
    }
    static dynamic Circle(dynamic doc, dynamic sketch, double x, double y, double z, double radius)
    {
        double[] v = ToSketch(sketch, x, y, z);
        return Present(doc.SketchManager.CreateCircleByRadius(v[0], v[1], v[2], radius / 1000), "CreateCircleByRadius");
    }
    static void EndSketch(dynamic doc, dynamic sketch)
    {
        dynamic feature = sketch.GetFeature(); doc.SketchManager.InsertSketch(true); doc.ClearSelection2(true);
        Need((bool)feature.Select2(false, 0), "Select sketch failed");
    }
    static dynamic Extrude(dynamic doc, double length)
    {
        dynamic f = Present(doc.FeatureManager.FeatureExtrusion2(true, false, false, 0, 0, length / 1000, 0.0, false, false, false, false, 0.0, 0.0, false, false, false, false, true, true, true, 0, 0.0, false), "FeatureExtrusion2");
        f.Name = "AxialExtrusion"; return f;
    }
    static void Cut(dynamic doc, bool forward = true)
    {
        Present(doc.FeatureManager.FeatureCut3(true, false, forward, 1, 0, 0.0, 0.0, false, false, false, false, 0.0, 0.0, false, false, false, false, false, true, true, false, true, false, 0, 0.0, false), "FeatureCut3");
    }
    static void MakePart(JsonNode d)
    {
        string key = S(d, "key"), kind = S(d, "kind"); dynamic doc;
        if (kind == "imported_auxiliary")
        {
            int errors = 0;
            doc = Present(app.LoadFile4(Path.Combine(source, S(d, "reference_step")), "", null, ref errors), "LoadFile4 auxiliary");
            Need(errors == 0, "STEP auxiliary import error " + errors);
        }
        else
        {
            doc = New("part_template", 1); dynamic sketch = Sketch(doc, 0);
            if (kind == "rectangle")
            {
                double w = N(d, "width") / 2000, h = N(d, "height") / 2000;
                Present(doc.SketchManager.CreateCornerRectangle(-w, -h, 0.0, w, h, 0.0), "rectangle");
            }
            else
            {
                dynamic circle = Circle(doc, sketch, 0, 0, 0, N(d, "radius"));
                doc.ClearSelection2(true); Need((bool)circle.Select4(false, null), "select diameter");
                Present(doc.AddDiameterDimension2(N(d, "radius") * .0012, 0.0, 0.0), "outer diameter dimension");
                doc.ClearSelection2(true);
                if (N(d, "bore") > 0) Circle(doc, sketch, 0, 0, 0, N(d, "bore"));
            }
            EndSketch(doc, sketch); Extrude(doc, N(d, "length"));
            if(kind=="divider")
            {
                sketch=Sketch(doc,0);
                double r=N(d,"radius")/1000,h=N(d,"height")/2000;
                Present(doc.SketchManager.CreateCornerRectangle(-r,h,0.0,r,2*r,0.0),"divider upper trim");
                Present(doc.SketchManager.CreateCornerRectangle(-r,-2*r,0.0,r,-h,0.0),"divider lower trim");
                EndSketch(doc,sketch);Cut(doc);
            }
            if (d["holes"] is JsonArray holes)
            {
                sketch = Sketch(doc, 0);
                foreach (var xy in holes) Circle(doc, sketch, xy[0].GetValue<double>(), xy[1].GetValue<double>(), 0, N(d, "hole_radius"));
                EndSketch(doc, sketch); Cut(doc);
            }
            if(d["bolt_holes"] is JsonArray bolts)
            {
                sketch=Sketch(doc,0);
                foreach(var xy in bolts) Circle(doc,sketch,xy[0].GetValue<double>(),xy[1].GetValue<double>(),0,N(d,"bolt_hole_radius"));
                EndSketch(doc,sketch);Cut(doc);
            }
            if (d["cut_y"] != null)
            {
                sketch = Sketch(doc, 0); double r = N(d, "radius") / 1000, y = N(d, "cut_y") / 1000;
                Present(doc.SketchManager.CreateCornerRectangle(-r, y, 0.0, r, 2 * r, 0.0), "baffle window");
                EndSketch(doc, sketch); Cut(doc);
            }
            if (d["radial_ports"] is JsonArray ports)
                foreach (var port in ports)
                {
                    bool x = S(port, "axis") == "X"; int sign = (int)N(port, "sign");
                    sketch = Sketch(doc, x ? 2 : 1); Circle(doc, sketch, 0, 0, N(port, "z"), N(input["parameters"], "nozzle_od") / 2 - N(input["parameters"], "nozzle_wall"));
                    double[] origin = ToSketch(sketch, 0, 0, 0), dir = ToSketch(sketch, x ? sign : 0, x ? 0 : sign, 0);
                    bool forward = dir[2] - origin[2] > 0;
                    EndSketch(doc, sketch); Cut(doc, forward);
                }
        }
        Rebuild(doc); CheckPart(doc, d);
        string path = Path.Combine(destination, key + ".SLDPRT"); Save(doc, path); paths.Add(key, path);
        app.CloseDoc((string)doc.GetTitle()); doc = Open(path, 1); Rebuild(doc); CheckPart(doc, d);
        Save(doc, Path.Combine(destination, key + "-native.step"));
        Log("part", new { key, editable = kind != "imported_auxiliary" });
    }
    static void CheckPart(dynamic doc, JsonNode d)
    {
        object[] bodies = (object[])doc.GetBodies2(0, false);
        Need(bodies != null && bodies.Length == 1, "Expected one solid body in " + S(d, "key"));
        dynamic body = bodies[0]; double[] mass = (double[])body.GetMassProperties(1.0);
        double measured = mass[3] * 1e9, expected = N(d, "volume_mm3");
        Need(Math.Abs(measured - expected) <= Math.Max(.5, expected * 1e-7), "Native volume mismatch " + S(d, "key") + ": " + measured + " != " + expected);
        // GetBodyBox is approximate; use a looser 1 mm envelope here. Python
        // re-parses exported STEP and measures exact bounding boxes at 0.02 mm.
        double[] bounds = (double[])body.GetBodyBox();
        for (int i = 0; i < 6; i++) Need(Math.Abs(bounds[i] * 1000 - d["bbox_mm"][i].GetValue<double>()) < 1, "Native bbox mismatch " + S(d, "key"));
        if (S(d, "kind") != "imported_auxiliary")
        {
            dynamic f = doc.FeatureByName("AxialExtrusion"); Present(f, "editable extrusion");
            dynamic dim = Present(doc.Parameter("D1@AxialExtrusion"), "editable axial dimension");
            Need(Math.Abs((double)dim.SystemValue * 1000 - N(d, "length")) < .001, "Extrusion dimension mismatch");
        }
    }
    static double[] Transform(JsonNode instance)
    {
        double angle = N(instance, "angle") * Math.PI / 180, c = Math.Cos(angle), s = Math.Sin(angle);
        return new[] { c, s, 0.0, -s, c, 0.0, 0.0, 0.0, 1.0, N(instance, "x") / 1000, N(instance, "y") / 1000, N(instance, "z") / 1000, 1.0, 0.0, 0.0, 0.0 };
    }
    static void MakeAssembly()
    {
        dynamic doc = New("assembly_template", 2);
        foreach (var item in input["instances"].AsArray())
        {
            Activate(doc);
            dynamic c = Present(doc.AddComponent5(paths[S(item, "key")], 0, "", false, "", 0.0, 0.0, 0.0), "AddComponent5");
            c.Name2 = S(item, "name"); c.Transform2 = app.GetMathUtility().CreateTransform(Transform(item));
            doc.ClearSelection2(true); Need((bool)c.Select4(false, null, false), "select component"); doc.FixComponent();
            Need((bool)c.IsFixed(),"Component was not fixed: "+S(item,"name"));
        }
        Rebuild(doc); CheckAssembly(doc); Save(doc, Path.Combine(destination, "cooler.SLDASM"));
        app.CloseDoc((string)doc.GetTitle()); doc = Open(Path.Combine(destination, "cooler.SLDASM"), 2); Rebuild(doc); CheckAssembly(doc);
        Save(doc, Path.Combine(destination, "cooler-native.step"));
    }
    static void CheckAssembly(dynamic doc)
    {
        object[] components = (object[])doc.GetComponents(true);
        Need(components != null && components.Length == input["instances"].AsArray().Count, "Assembly component count mismatch");
        foreach (dynamic c in components)
        {
            Need(!c.IsSuppressed() && c.GetModelDoc2() != null, "Unresolved or suppressed component: " + (string)c.Name2);
            Need((bool)c.IsFixed(),"Reopened component is floating: "+(string)c.Name2);
            string name = (string)c.Name2;
            var item = input["instances"].AsArray().FirstOrDefault(i => name == S(i, "name") || name.StartsWith(S(i, "name") + "-"));
            Need(item != null, "Unexpected component: " + name);
            double[] actual = (double[])c.Transform2.ArrayData, expected = Transform(item);
            for (int i = 0; i < 13; i++) Need(Math.Abs(actual[i] - expected[i]) < 1e-7, "Component transform mismatch: " + name);
        }
        Log("assembly-reopened", new { count = components.Length, fixed_components = true, solver_mates = false });
    }
    static dynamic View(dynamic drawing, string path, string orientation, double x, double y, double scale)
    {
        dynamic view = Present(drawing.CreateDrawViewFromModelView3(path, orientation, x, y, 0.0), "drawing view " + orientation);
        view.UseSheetScale = false; view.ScaleDecimal = scale; return view;
    }
    static void Note(dynamic drawing, string text, double x, double y)
    {
        drawing.ClearSelection2(true); dynamic n = Present(drawing.InsertNote(text), "drawing note");
        Need((bool)n.GetAnnotation().SetPosition2(x, y, 0.0), "note placement");
    }
    static void Sheet(dynamic drawing, string name, bool first, double scale)
    {
        if (first)
        {
            drawing.GetCurrentSheet().SetName(name);
            Need((bool)drawing.SetupSheet6(name, 11, 13, 1.0, 1 / scale, true, "", 1.189, .841, "", false, .01, .01, .01, .01, 4, 6), "SetupSheet6 A0");
        }
        else Need((bool)drawing.NewSheet4(name, 11, 13, 1.0, 1 / scale, true, "", 1.189, .841, "", .01, .01, .01, .01, 4, 6), "NewSheet4 A0");
        Need((bool)drawing.ActivateSheet(name), "ActivateSheet");
        Note(drawing, "KEROSENE COOLER | " + name + " | mm | GEOMETRY REVIEW - NOT FOR FABRICATION", .04, .80);
    }
    static void MakeDrawing()
    {
        dynamic drawing = New("drawing_template", 3); string assembly = Path.Combine(destination, "cooler.SLDASM");
        double scale = Math.Min(.1, 1040 / (N(input["parameters"], "tube_length")+2*N(input["parameters"],"channel_length")));
        Sheet(drawing, "01-assembly", true, scale);
        dynamic side = View(drawing, assembly, "*Right", .594, .687, scale);
        View(drawing, assembly, "*Front", .84, .24, Math.Min(.2,200/N(input["parameters"],"shell_id")));
        Need((bool)drawing.ActivateView((string)side.Name), "Activate section parent"); drawing.ClearSelection2(true);
        // Model coordinates for the sketch inside the activated drawing view.
        double extent = (N(input["parameters"], "tube_length") + 2 * N(input["parameters"], "channel_length")) / 1000;
        double tubeRow=N(input["parameters"],"tube_pitch")/2000;
        dynamic segment = Present(drawing.SketchManager.CreateLine(-extent, tubeRow, 0.0, extent, tubeRow, 0.0), "longitudinal section line");
        drawing.ClearSelection2(true); Need((bool)segment.Select4(false, null), "select section line");
        dynamic section = Present(drawing.CreateSectionViewAt5(.594, .475, 0.0, "A", 0, null, 0.0), "CreateSectionViewAt5");
        Present(section.GetSection(), "section definition");
        Need((bool)drawing.ActivateView((string)side.Name), "activate BOM view");
        Present(side.InsertBomTable4(false, .035, .367, 1, 0, "", S(config, "bom_template"), false, 0, false), "BOM table");
        drawing.ActivateView("");
        Note(drawing, $"Tube length {N(input["parameters"], "tube_length")} mm; shell ID {N(input["parameters"], "shell_id")} mm; tubes {N(input["parameters"], "tube_count")}; 2 tube passes", .05, .06);
        Sheet(drawing, "02-bundle", false, .45);
        View(drawing, paths["tube_sheet"], "*Front", .31, .49, Math.Min(.5, 450 / N(input["parameters"], "flange_od")));
        View(drawing, paths["tube_sheet"], "*Right", .64, .49, .45);
        View(drawing, paths["baffle"], "*Front", .92, .49, Math.Min(.4, 350 / N(input["parameters"], "flange_od")));
        View(drawing,paths["tube"],"*Front",.87,.165,Math.Min(5,150/N(input["parameters"],"tube_od")));
        object dims = drawing.InsertModelAnnotations3(0, 8, true, true, false, false);
        Need(dims is Array a && a.Length > 0, "No model dimensions inserted on tube-sheet drawing");
        Note(drawing, $"{N(input["parameters"], "tube_count")} x DIA {N(input["parameters"], "tube_od") + N(input["parameters"], "hole_clearance")} holes; pitch {N(input["parameters"], "tube_pitch")}; tube sheet thickness {N(input["parameters"], "tube_sheet_thickness")}", .06, .12);
        Sheet(drawing, "03-parts", false, scale);
        View(drawing, paths["shell"], "*Right", .35, .65, Math.Min(.05,460/N(input["parameters"],"tube_length")));
        View(drawing, paths["shell"], "*Front", .08, .65,.1);
        View(drawing, paths["channel_front"],"*Front",.74,.65,.2);
        View(drawing, paths["channel_front"],"*Right",1.0,.65,.2);
        View(drawing, paths["flange"],"*Front",.205,.405,.2);
        View(drawing, paths["flange"],"*Right",.44,.405,.2);
        View(drawing, paths["shell_nozzle_0"],"*Front",.85,.41,1.0);
        View(drawing, paths["shell_nozzle_0"],"*Right",1.07,.41,1.0);
        View(drawing, paths["head"], "*Front", .205, .175, Math.Min(.2, 180 / N(input["parameters"], "shell_id")));
        View(drawing, paths["head"], "*Right", .44, .175, Math.Min(.2, 180 / N(input["parameters"], "shell_id")));
        View(drawing, paths["saddle_0"],"*Isometric",.93,.175,.25);
        dims = drawing.InsertModelAnnotations3(0, 8, true, true, false, false);
        Need(dims is Array b && b.Length > 0, "No model dimensions inserted on principal parts drawing");
        Note(drawing, "Flat heads/thicknesses, nozzles, saddles, thermal expansion and code compliance: engineering review pending. No thread or weld detail.", .05, .12);
        Rebuild(drawing); string path = Path.Combine(destination, "cooler.SLDDRW"); Save(drawing, path);
        app.CloseDoc((string)drawing.GetTitle()); drawing = Open(path, 3); Rebuild(drawing);
        string[] sheets = (string[])drawing.GetSheetNames(); Need(sheets.Length == 3, "Expected 3 A0 drawing sheets");
        bool reopenedSection=false;
        int reopenedDimensionViews=0;
        foreach (string name in sheets)
        {
            Need((bool)drawing.ActivateSheet(name), "reopen sheet"); dynamic sheet = drawing.GetCurrentSheet();
            double width = 0, height = 0; sheet.GetSize(ref width, ref height);
            Need(Math.Abs(width - 1.189) < 1e-5 && Math.Abs(height - .841) < 1e-5, "A0 sheet size mismatch");
            object[] views = (object[])sheet.GetViews(); Need(views != null && views.Length >= 2, "Missing drawing views");
            foreach(dynamic modelView in views)
            {
                if(modelView.GetSection()!=null)reopenedSection=true;
                if(modelView.GetFirstDisplayDimension5()!=null)reopenedDimensionViews++;
            }
            Save(drawing, Path.Combine(destination, name + ".dxf"));
            Save(drawing, Path.Combine(destination, name + ".dwg"));
        }
        Need(reopenedSection,"No section definition survived drawing reopen");
        Need(reopenedDimensionViews>=2,"Model dimensions did not survive drawing reopen");
        Save(drawing, Path.Combine(destination, "cooler.pdf"));
        Log("drawing-reopened", new { sheets = sheets.Length, paper_mm = new[] { 1189, 841 }, section_reopened = reopenedSection,dimensioned_views=reopenedDimensionViews });
    }
}
