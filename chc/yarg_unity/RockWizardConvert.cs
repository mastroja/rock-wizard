// RockWizard: turn a VRM model into a YARG character (.yargchar) with nobody at the Unity editor.
// Goes in the YARG project's Assets/Editor folder. Run as:
//   Unity.exe -batchmode -quit -projectPath <YARG> -executeMethod RockWizardConvert.Run
//             -logFile <log> -vrm <in.vrm> -out <out.yargchar> [-charName <name>]
// The character carries no animations of its own, so YARG lets it take any band slot it supports
// and plays its default guitar, bass or singing animations on it.
using System;
using System.IO;
using UnityEditor;
using UnityEngine;
using UniVRM10;
using YARG.Helpers;
using YARG.Venue.Characters;

public static class RockWizardConvert
{
    private const string WORK_FOLDER = "Assets/RockWizardImport";

    public static void Run()
    {
        try
        {
            Convert(Arg("-vrm"), Arg("-out"), Arg("-charName"));
        }
        catch (Exception ex)
        {
            Debug.LogError("[RockWizard] failed: " + ex);
            EditorApplication.Exit(1);
            return;
        }

        EditorApplication.Exit(0);
    }

    private static void Convert(string vrm, string output, string charName)
    {
        if (vrm == null || output == null || !File.Exists(vrm))
        {
            throw new ArgumentException("Give -vrm <an existing .vrm file> and -out <a .yargchar path>.");
        }

        output = Path.GetFullPath(output);
        charName ??= Path.GetFileNameWithoutExtension(vrm);

        if (!AssetDatabase.IsValidFolder(WORK_FOLDER))
        {
            AssetDatabase.CreateFolder("Assets", "RockWizardImport");
        }

        // A plain name inside the project, whatever the file was called outside it
        string id = "c" + Guid.NewGuid().ToString("N");
        string vrmAsset = $"{WORK_FOLDER}/{id}.vrm";
        string prefabAsset = $"{WORK_FOLDER}/{id}.prefab";

        try
        {
            File.Copy(vrm, vrmAsset);
            AssetDatabase.ImportAsset(vrmAsset, ImportAssetOptions.ForceSynchronousImport);
            UseUrpShaders(vrmAsset);

            var model = AssetDatabase.LoadAssetAtPath<GameObject>(vrmAsset);
            if (model == null || model.GetComponent<Vrm10Instance>() == null)
            {
                throw new InvalidDataException("This is not a VRM 1.0 model. In VRoid Studio, export as VRM1.0.");
            }

            var animator = model.GetComponent<Animator>();
            if (animator == null || animator.avatar == null || !animator.avatar.isHuman)
            {
                throw new InvalidDataException("The model has no humanoid skeleton, so it cannot be animated.");
            }

            // A shader from Unity's old built-in pipeline draws nothing in YARG: the character is there but unseen
            foreach (var renderer in model.GetComponentsInChildren<Renderer>(true))
            {
                foreach (var material in renderer.sharedMaterials)
                {
                    var shader = material == null || material.shader == null ? "none" : material.shader.name;
                    if (shader is "none" or "VRM10/MToon10" or "Standard")
                    {
                        throw new InvalidDataException(
                            $"{renderer.name} got the shader '{shader}', which YARG cannot draw.");
                    }
                }
            }

            var instance = (GameObject) PrefabUtility.InstantiatePrefab(model);
            instance.name = charName;
            instance.AddComponent<VRMCharacter>();
            var prefab = PrefabUtility.SaveAsPrefabAsset(instance, prefabAsset);
            UnityEngine.Object.DestroyImmediate(instance);

            Directory.CreateDirectory(Path.GetDirectoryName(output));
            var started = DateTime.UtcNow;
            BackgroundHelper.ExportCharacter(prefab, output, charName, "RockWizard", "", false);

            // The exporter reports some failures in a dialog, which batch mode never shows
            if (!File.Exists(output) || File.GetLastWriteTimeUtc(output) < started.AddSeconds(-5))
            {
                throw new IOException("YARG's exporter wrote no file. The log above says why.");
            }

            Debug.Log("[RockWizard] wrote " + output);
        }
        finally
        {
            AssetDatabase.DeleteAsset(prefabAsset);
            AssetDatabase.DeleteAsset(vrmAsset);
        }
    }

    // The VRM importer picks shaders by the pipeline that is running, and in batch mode none is until
    // something has been drawn, so it falls back to the built-in ones. YARG uses URP: say so outright.
    private static void UseUrpShaders(string vrmAsset)
    {
        var importer = AssetImporter.GetAtPath(vrmAsset);
        var settings = new SerializedObject(importer);
        var pipeline = settings.FindProperty("RenderPipeline");
        int urp = pipeline == null ? -1 : Array.IndexOf(pipeline.enumNames, "UniversalRenderPipeline");
        if (urp < 0)
        {
            throw new InvalidOperationException("This version of UniVRM has no render pipeline choice.");
        }

        pipeline.enumValueIndex = urp;
        settings.ApplyModifiedPropertiesWithoutUndo();
        importer.SaveAndReimport();
    }

    private static string Arg(string flag)
    {
        var args = Environment.GetCommandLineArgs();
        int i = Array.IndexOf(args, flag);
        return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
    }
}
