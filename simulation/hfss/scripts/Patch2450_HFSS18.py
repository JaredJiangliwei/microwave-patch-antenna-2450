# -*- coding: utf-8 -*-
"""HFSS 18.2 (IronPython 2.7). Open Electronics Desktop, then Tools > Run Script.

Run from a writable folder. The script creates a new, timestamped output folder
beside itself, saves a new .aedt project, solves and exports S11 in dB to CSV.
Review HFSS's convergence table before using the results. Set SOLVE = False
to build the geometry, port, sweep and report without running the analysis.
Dimensions below are in mm. The port is at the PCB launch, without an SMA
body, solder fillets, surface finish or silkscreen. The dielectric thickness
is a model assumption; substitute the shop's actual stack-up when available.
"""
import os
from datetime import datetime
import ScriptEnv

SOLVE = True
BOARD_X, BOARD_Y = 60.0, 55.0
PATCH_W, PATCH_L = 37.23, 28.45
PATCH_START, INSET, SIDE_GAP = 15.0, 8.0, 1.0
FEED_W, TIP_W = 3.05, 1.80
H, COPPER_T = 1.60, 0.035
EPS_R, TAN_D = 4.4, 0.020
BOARD_CLEARANCE = 0.25
AIR_MARGIN = 40.0
X_CENTER = BOARD_X / 2.0

ScriptEnv.Initialize("Ansoft.ElectronicsDesktop")
oDesktop.RestoreWindow()
project = oDesktop.NewProject()
project.InsertDesign("HFSS", "Patch2450", "DrivenModal", "")
design = project.SetActiveDesign("Patch2450")
editor = design.SetActiveEditor("3D Modeler")
editor.SetModelUnits(["NAME:Units Parameter", "Units:=", "mm", "Rescale:=", False])
materials = project.GetDefinitionManager()
materials.AddMaterial(["NAME:FR4_Patch", "CoordinateSystemType:=", "Cartesian",
                       "BulkOrSurfaceType:=", 1,
                       ["NAME:PhysicsTypes", "set:=", ["Electromagnetic"]],
                       "permittivity:=", str(EPS_R), "dielectric_loss_tangent:=", str(TAN_D)])


def mm(value):
    return "%.6fmm" % value


def attributes(name, material):
    rgb = {"copper": "(210 132 45)", "FR4_Patch": "(107 145 83)",
           "vacuum": "(160 193 213)"}
    return ["NAME:Attributes", "Name:=", name, "Flags:=", "",
            "Color:=", rgb[material], "Transparency:=", 0.87 if material == "vacuum" else 0,
            "PartCoordinateSystem:=", "Global", "MaterialValue:=", '"' + material + '"',
            "SolveInside:=", material != "copper"]


def box(name, origin, size, material):
    x, y, z = origin
    dx, dy, dz = size
    editor.CreateBox(["NAME:BoxParameters", "XPosition:=", mm(x), "YPosition:=", mm(y),
                      "ZPosition:=", mm(z), "XSize:=", mm(dx), "YSize:=", mm(dy),
                      "ZSize:=", mm(dz)], attributes(name, material))


def cylinder(name, x, y, z, radius, height, material):
    editor.CreateCylinder(["NAME:CylinderParameters", "XCenter:=", mm(x), "YCenter:=", mm(y),
                           "ZCenter:=", mm(z), "Radius:=", mm(radius), "Height:=", mm(height),
                           "WhichAxis:=", "Z", "NumSides:=", "0"], attributes(name, material))


def polygon(name, vertices, material):
    # An explicit closing vertex and a segment for every edge match HFSS's recorder.
    points = ["NAME:PolylinePoints"]
    for x, y, z in vertices + [vertices[0]]:
        points.append(["NAME:PLPoint", "X:=", mm(x), "Y:=", mm(y), "Z:=", mm(z)])
    segments = ["NAME:PolylineSegments"]
    for i in range(len(vertices)):
        segments.append(["NAME:PLSegment", "SegmentType:=", "Line",
                         "StartIndex:=", i, "NoOfPoints:=", 2])
    editor.CreatePolyline(["NAME:PolylineParameters", "IsPolylineCovered:=", True,
                           "IsPolylineClosed:=", True, points, segments,
                           ["NAME:PolylineXSection", "XSectionType:=", "None",
                            "XSectionOrient:=", "Auto", "XSectionWidth:=", "0mm",
                            "XSectionTopWidth:=", "0mm", "XSectionHeight:=", "0mm",
                            "XSectionNumSegments:=", "0", "XSectionBendType:=", "Corner"]],
                          attributes(name, material))


def subtract(blank, tools, keep=False):
    editor.Subtract(["NAME:Selections", "Blank Parts:=", blank, "Tool Parts:=", ",".join(tools)],
                    ["NAME:SubtractParameters", "KeepOriginals:=", keep])


def face_at(name, x, y, z):
    return int(editor.GetFaceByPosition(["NAME:FaceParameters", "BodyName:=", name,
                                         "XPosition:=", mm(x), "YPosition:=", mm(y),
                                         "ZPosition:=", mm(z)]))


box("Substrate", (0, 0, 0), (BOARD_X, BOARD_Y, H), "FR4_Patch")
box("Ground", (BOARD_CLEARANCE, BOARD_CLEARANCE, -COPPER_T),
    (BOARD_X - 2 * BOARD_CLEARANCE, BOARD_Y - 2 * BOARD_CLEARANCE, COPPER_T), "copper")
for label, x in [("L", X_CENTER - 3.85), ("R", X_CENTER + 1.85)]:
    box("Land" + label, (x, BOARD_CLEARANCE, H), (2.0, 4.75 - BOARD_CLEARANCE, COPPER_T),
        "copper")

# Top and bottom via pads are wholly contained in their respective copper lands.
# Model the finished 0.30 mm bore and an assumed 25 um copper barrel wall.
via_names, drill_names = [], []
for i, (x, y) in enumerate([(x, y) for x in (X_CENTER - 3.15, X_CENTER + 3.15)
                            for y in (1.15, 3.90)]):
    via, drill = "Via" + str(i), "Bore" + str(i)
    cylinder(via, x, y, 0, 0.175, H, "copper")
    cylinder(drill, x, y, -COPPER_T, 0.150, H + 2 * COPPER_T, "vacuum")
    via_names.append(via)
    drill_names.append(drill)
subtract("Substrate", via_names, True)
editor.Unite(["NAME:Selections", "Selections:=", ",".join(["Ground"] + via_names
                                                         + ["LandL", "LandR"])],
             ["NAME:UniteParameters", "KeepOriginals:=", False])
subtract("Ground", drill_names)

# One continuous RF outline. The two notches are open at the feed-side patch edge.
hw, hf, ht = PATCH_W / 2.0, FEED_W / 2.0, TIP_W / 2.0
end, slot = PATCH_START + PATCH_L, PATCH_START + INSET
xy = [(ht, BOARD_CLEARANCE), (ht, 4.25), (hf, 6.25), (hf, slot),
      (hf + SIDE_GAP, slot), (hf + SIDE_GAP, PATCH_START), (hw, PATCH_START),
      (hw, end), (-hw, end), (-hw, PATCH_START), (-hf - SIDE_GAP, PATCH_START),
      (-hf - SIDE_GAP, slot), (-hf, slot), (-hf, 6.25), (-ht, 4.25),
      (-ht, BOARD_CLEARANCE)]
polygon("PatchAndFeed", [(X_CENTER + x, y, H) for x, y in xy], "copper")
editor.SweepAlongVector(["NAME:Selections", "Selections:=", "PatchAndFeed",
                         "NewPartsModelFlag:=", "Model"],
                        ["NAME:VectorSweepParameters", "DraftAngle:=", "0deg",
                         "DraftType:=", "Round", "CheckFaceFaceIntersection:=", False,
                         "SweepVectorX:=", "0mm", "SweepVectorY:=", "0mm",
                         "SweepVectorZ:=", mm(COPPER_T)])

# Remove the PCB's solids from the enclosing air, then select JUST its outer faces.
a = AIR_MARGIN
zlo, zhi = -a - COPPER_T, H + COPPER_T + a
box("Air", (-a, -a, zlo), (BOARD_X + 2*a, BOARD_Y + 2*a, zhi - zlo), "vacuum")
subtract("Air", ["Substrate", "Ground", "PatchAndFeed"], True)
cx, cy, cz = X_CENTER, BOARD_Y / 2.0, H / 2.0
outside = [(-a, cy, cz), (BOARD_X + a, cy, cz), (cx, -a, cz),
           (cx, BOARD_Y + a, cz), (cx, cy, zlo), (cx, cy, zhi)]
boundaries = design.GetModule("BoundarySetup")
boundary_faces = [face_at("Air", x, y, z) for x, y, z in outside]
if len(set(boundary_faces)) != 6:
    raise RuntimeError("Unable to identify the six outer air-box faces.")
boundaries.AssignRadiation(["NAME:Radiation", "Faces:=", boundary_faces,
                            "IsFssReference:=", False, "IsForPML:=", False])

yp = BOARD_CLEARANCE
polygon("LaunchPort", [(cx - ht, yp, 0), (cx + ht, yp, 0),
                       (cx + ht, yp, H), (cx - ht, yp, H)], "vacuum")
pface = int(editor.GetFaceIDs("LaunchPort")[0])
boundaries.AssignLumpedPort(["NAME:1", "Faces:=", [pface], "RenormalizeAllTerminals:=", True,
                             "DoDeembed:=", False, ["NAME:Modes", ["NAME:Mode1", "ModeNum:=", 1,
                             "UseIntLine:=", True, ["NAME:IntLine", "Start:=", [mm(cx), mm(yp), "0mm"],
                             "End:=", [mm(cx), mm(yp), mm(H)]], "CharImp:=", "Zpi",
                             "AlignmentGroup:=", 0, "RenormImp:=", "50ohm"]],
                             "ShowReporterFilter:=", False, "ReporterFilter:=", [True],
                             "Impedance:=", "50ohm"])

mesh = design.GetModule("MeshSetup")
mesh.AssignLengthOp(["NAME:PortMesh", "RefineInside:=", False, "Faces:=", [pface],
                     "RestrictElem:=", False, "RestrictLength:=", True, "MaxLength:=", "0.30mm"])
mesh.AssignLengthOp(["NAME:PatchMesh", "RefineInside:=", False, "Objects:=", ["PatchAndFeed"],
                     "RestrictElem:=", False, "RestrictLength:=", True, "MaxLength:=", "1.2mm"])
analysis = design.GetModule("AnalysisSetup")
analysis.InsertSetup("HfssDriven", ["NAME:Setup1", "Frequency:=", "2.45GHz",
                     "MaxDeltaS:=", 0.015, "MaximumPasses:=", 15, "MinimumPasses:=", 3,
                     "MinimumConvergedPasses:=", 2, "PercentRefinement:=", 25, "IsEnabled:=", True])
analysis.InsertFrequencySweep("Setup1", ["NAME:Sweep", "IsEnabled:=", True,
                              "RangeType:=", "LinearCount", "RangeStart:=", "2.1GHz",
                              "RangeEnd:=", "2.8GHz", "RangeCount:=", 701,
                              "Type:=", "Interpolating", "SaveFields:=", False,
                              "SaveRadFields:=", False, "InterpTolerance:=", 0.2,
                              "InterpMaxSolns:=", 100, "InterpMinSolns:=", 5,
                              "InterpMinSubranges:=", 1, "InterpUseS:=", True])
reports = design.GetModule("ReportSetup")
reports.CreateReport("S11_dB", "Modal Solution Data", "XY Plot", "Setup1 : Sweep",
                     ["Domain:=", "Sweep"], ["Freq:=", ["All"]],
                     ["X Component:=", "Freq", "Y Component:=", ["dB(S(1,1))"]], [])
editor.FitAll()

folder = os.path.dirname(os.path.abspath(__file__))
out = os.path.join(folder, "HFSS_run_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
os.makedirs(out)
project.SaveAs(os.path.join(out, "Patch2450.aedt"), True)
if SOLVE:
    design.Analyze("Setup1")
    project.Save()
    reports.ExportToFile("S11_dB", os.path.join(out, "S11_dB.csv"))
