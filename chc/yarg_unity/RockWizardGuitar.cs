// RockWizard: YARG's default guitar with your own paint, built with nobody at the Unity editor.
// The hand and strap points are the default guitar's own, so characters hold it the same way.
//   -executeMethod RockWizardGuitar.Run    -art <body.png> -out <file.yarginst> -title <name>
//                                          -guard <#rrggbb> -metal <0|1> -neck <#rrggbb> -board <#rrggbb>
//   -executeMethod RockWizardGuitar.Layers -out <folder>   (the front view, part by part, for the app's preview)
using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;
using YARG.Helpers;

public static class RockWizardGuitar
{
    private const string WORK = "Assets/RockWizardImport";
    private const string SOURCE = "Assets/Resources/Instruments/Guitar/DefaultGuitar.prefab";

    // Metres on the body mesh: z runs along the neck (towards the head is negative), x across.
    // The art covers the body; the preview covers the whole guitar. web/app.js uses the same numbers.
    private const float ArtZ0 = -0.24f, ArtZ1 = 0.23f, ArtX0 = -0.16f, ArtX1 = 0.17f;
    private const float ViewZ0 = -0.71f, ViewZ1 = 0.25f, ViewX0 = -0.18f, ViewX1 = 0.19f;
    private const int ViewWide = 1600, ViewHigh = 617;

    // The default guitar's flat-coloured materials, by the start of their names
    private static readonly string[] Parts = { "body:Red", "guard:White.", "neck:Wood light", "board:Wood Dark" };

    public static void Run() => Guard(() =>
    {
        string output = Path.GetFullPath(Arg("-out")), art = Arg("-art");
        if (!AssetDatabase.IsValidFolder(WORK))
        {
            AssetDatabase.CreateFolder("Assets", "RockWizardImport");
        }

        string id = "g" + Guid.NewGuid().ToString("N");
        string folder = $"{WORK}/{id}";
        AssetDatabase.CreateFolder(WORK, id);
        try
        {
            string texPath = $"{folder}/body.png";
            File.Copy(art, texPath);
            AssetDatabase.ImportAsset(texPath, ImportAssetOptions.ForceSynchronousImport);
            var importer = (TextureImporter) AssetImporter.GetAtPath(texPath);
            importer.wrapMode = TextureWrapMode.Clamp;  // the neck's edges take the colour at the art's edge
            importer.maxTextureSize = 1024;
            importer.SaveAndReimport();
            var texture = AssetDatabase.LoadAssetAtPath<Texture2D>(texPath);

            var guitar = Spawn();
            guitar.name = Arg("-title") ?? "RockWizard guitar";
            var body = guitar.GetComponentsInChildren<MeshRenderer>().First(r => Part(r, "body") >= 0);
            int bodyPart = Part(body, "body");
            var materials = body.sharedMaterials;
            for (int i = 0; i < materials.Length; i++)
            {
                var name = NameOf(materials[i]);
                if (name == null)
                {
                    continue;
                }

                var paint = new Material(materials[i]);
                if (name == "body")
                {
                    paint.SetTexture("_BaseMap", texture);
                    paint.SetColor("_BaseColor", Color.white);
                    paint.SetFloat("_Smoothness", 0.85f);
                }
                else
                {
                    paint.SetColor("_BaseColor", Colour("-" + name));
                    if (name == "guard")
                    {
                        paint.SetFloat("_Metallic", Arg("-metal") == "1" ? 0.8f : 0f);
                        paint.SetFloat("_Smoothness", 0.7f);
                    }
                }

                AssetDatabase.CreateAsset(paint, $"{folder}/{name}.mat");
                materials[i] = paint;
            }

            body.sharedMaterials = materials;
            LayFlat(body.GetComponent<MeshFilter>(), bodyPart, $"{folder}/body.asset");

            var prefab = PrefabUtility.SaveAsPrefabAsset(guitar, $"{folder}/guitar.prefab");
            UnityEngine.Object.DestroyImmediate(guitar);
            Directory.CreateDirectory(Path.GetDirectoryName(output));
            var started = DateTime.UtcNow;
            BackgroundHelper.ExportInstrument(prefab, output, prefab.name, "RockWizard", "");
            if (!File.Exists(output) || File.GetLastWriteTimeUtc(output) < started.AddSeconds(-5))
            {
                throw new IOException("YARG's exporter wrote no file. The log above says why.");
            }
        }
        finally
        {
            AssetDatabase.DeleteAsset(folder);
        }
    });

    // White-with-alpha masks for the parts that take a colour, and the hardware as it looks
    public static void Layers() => Guard(() =>
    {
        var output = Path.GetFullPath(Arg("-out"));
        Directory.CreateDirectory(output);
        var guitar = Spawn();
        var renderers = guitar.GetComponentsInChildren<MeshRenderer>();
        var body = renderers.First(r => Part(r, "body") >= 0);
        var strings = renderers.First(r => r.name == "Strings");
        var at = body.transform;
        var mesh = body.GetComponent<MeshFilter>().sharedMesh;
        float front = at.InverseTransformPoint(strings.bounds.center).y >= mesh.bounds.center.y ? 1 : -1;

        var camera = new GameObject("shot").AddComponent<Camera>();
        camera.orthographic = true;
        camera.orthographicSize = (ViewX1 - ViewX0) / 2 * at.lossyScale.x;
        camera.aspect = (float) ViewWide / ViewHigh;
        camera.clearFlags = CameraClearFlags.SolidColor;
        camera.backgroundColor = Color.black;
        var forward = at.TransformDirection(Vector3.down * front);
        var up = at.TransformDirection(Vector3.right);  // +x up puts the neck on the right
        camera.transform.position = at.TransformPoint((ViewX0 + ViewX1) / 2, 0, (ViewZ0 + ViewZ1) / 2) - forward * 2;
        camera.transform.rotation = Quaternion.LookRotation(forward, up);
        var light = new GameObject("sun").AddComponent<Light>();
        light.type = LightType.Directional;
        light.intensity = 1.3f;
        light.transform.rotation = Quaternion.LookRotation(forward - up * 0.4f, up);
        RenderSettings.ambientLight = new Color(0.55f, 0.55f, 0.6f);

        var lit = Shoot(camera);
        var own = renderers.ToDictionary(r => r, r => r.sharedMaterials);
        var shader = Shader.Find("Universal Render Pipeline/Unlit");
        var white = new Material(shader);
        var black = new Material(shader);
        white.SetColor("_BaseColor", Color.white);
        black.SetColor("_BaseColor", Color.black);

        Color32[] Mask(Func<string, bool> wanted)
        {
            foreach (var r in renderers)
            {
                r.sharedMaterials = own[r].Select(m =>
                    wanted(r.name == "Strings" ? null : NameOf(m)) ? white : black).ToArray();
            }

            return Shoot(camera);
        }

        foreach (var part in Parts.Select(p => p.Split(':')[0]))
        {
            Save(Mask(n => n == part).Select(c => new Color32(255, 255, 255, c.r)).ToArray(),
                Path.Combine(output, part + ".png"));
        }

        var rest = Mask(n => n == null);
        Save(lit.Select((c, i) => new Color32(c.r, c.g, c.b, rest[i].r)).ToArray(), Path.Combine(output, "top.png"));
    });

    private static GameObject Spawn() =>
        (GameObject) PrefabUtility.InstantiatePrefab(AssetDatabase.LoadAssetAtPath<GameObject>(SOURCE));

    // Which paintable part a material is, or null for the hardware
    private static string NameOf(Material material) =>
        Parts.Select(p => p.Split(':')).Where(p => material.name.StartsWith(p[1])).Select(p => p[0]).FirstOrDefault();

    private static int Part(MeshRenderer renderer, string part) =>
        renderer.name == "Strings" ? -1 : Array.FindIndex(renderer.sharedMaterials, m => NameOf(m) == part);

    // The body comes with no paint layout, so give it one: the art laid on as seen from the front
    private static void LayFlat(MeshFilter filter, int part, string path)
    {
        var mesh = UnityEngine.Object.Instantiate(filter.sharedMesh);
        mesh.name = filter.sharedMesh.name;
        var at = mesh.vertices;
        var uv = mesh.uv;
        foreach (int i in mesh.GetIndices(part))
        {
            uv[i] = new Vector2((ArtZ1 - at[i].z) / (ArtZ1 - ArtZ0), (at[i].x - ArtX0) / (ArtX1 - ArtX0));
        }

        mesh.uv = uv;
        AssetDatabase.CreateAsset(mesh, path);
        filter.sharedMesh = mesh;
    }

    private static Color32[] Shoot(Camera camera)
    {
        var target = new RenderTexture(ViewWide, ViewHigh, 24) { antiAliasing = 4 };
        camera.targetTexture = target;
        camera.Render();
        RenderTexture.active = target;
        var image = new Texture2D(ViewWide, ViewHigh, TextureFormat.RGB24, false);
        image.ReadPixels(new Rect(0, 0, ViewWide, ViewHigh), 0, 0);
        RenderTexture.active = null;
        camera.targetTexture = null;
        return image.GetPixels32();
    }

    private static void Save(Color32[] pixels, string path)
    {
        var image = new Texture2D(ViewWide, ViewHigh, TextureFormat.RGBA32, false);
        image.SetPixels32(pixels);
        File.WriteAllBytes(path, image.EncodeToPNG());
    }

    private static Color Colour(string flag)
    {
        if (!ColorUtility.TryParseHtmlString(Arg(flag), out var colour))
        {
            throw new ArgumentException("Not a colour: " + flag);
        }

        return colour;
    }

    private static string Arg(string flag)
    {
        var args = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(args, flag);
        return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
    }

    private static void Guard(Action work)
    {
        try
        {
            work();
        }
        catch (Exception ex)
        {
            Debug.LogError("[RockWizard] failed: " + ex);
            EditorApplication.Exit(1);
            return;
        }

        EditorApplication.Exit(0);
    }
}
