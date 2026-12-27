// vy_occt.h: the Open CASCADE triangulation Da Ponte's mesh worker (compiler/src/meshwork.dp) asks for, so a part's
// triangles are the ones CadQuery's Shape.tessellate gives the Python evaluator. The Open CASCADE called is the one
// inside Gmsh's library (it exports it); `daponte setup occt` places the headers of that version, so this header
// compiles against what the library holds.
//
//   vy_occt_tessellate(path, tolerance, angular, &xyz, &tris)   the shape in the BREP file meshed as CadQuery
//       meshes it (BRepMesh_IncrementalMesh, the tolerance relative, not in parallel): every face's nodes, x y z in
//       turn, and its triangles as node indices counted from 0 across the faces, the corners of a reversed face
//       taken 1 3 2; its value is the number of triangles, or -1 when the file cannot be read
//   vy_occt_tessellate_exact(path, tolerance, angular, &xyz, &tris)   the same, meshed afresh with the tolerance
//       absolute (mm), as std_cad.triangles meshes a part for cad.drop
//   vy_occt_curved_bounds(&box)   the box of the curved faces of the solids in Gmsh's current model and of their
//       edges that are not lines, each as CadQuery's BoundingBox boxes it (BRepBndLib::AddOptimal:
//       the surface over the face's parameters, trimmed to its edges, no shape tolerance): xmin ymin zmin xmax ymax zmax. The model goes through a BREP file of this
//       process's own in the temporary folder (written with every digit, so nothing is lost); its value is the
//       number of solids (and no box when no face is curved), or -1 when the model cannot be passed
//
//   vy_occt_write_stl(path, out, tolerance, angular)   the shape in the BREP file written to `out` as CadQuery's
//       exportStl writes it: meshed by BRepMesh_IncrementalMesh (relative, in parallel), then every face's triangles
//       in the order StlAPI_Writer takes them, as binary STL (Open CASCADE's header, each normal the unit cross
//       product of the corners, all in 32-bit floats); its value is the number of triangles, or -1 when the BREP
//       file cannot be read or the STL cannot be written; a path "@LIST" writes an assembly, LIST a file with a
//       line "M00 M01 M02 M03 M10 M11 M12 M13 M20 M21 M22 M23 PATH" for each instance, its part placed by the
//       transform (rows, mm)
//   vy_occt_write_step(path, out, name)   the shape written as STEP as CadQuery's exportStep writes it (pcurves on,
//       precision mode 0, millimetres); 0 when written, -1 when not
//   vy_occt_laser(path, kerf, &xy, &counts)   the cut paths of the flat part in the BREP file as std_laser.outlines
//       gives them: each top face's outer wire offset out by half the kerf and its inner wires in by half (Open
//       CASCADE's 2-D offset with sharp corners, as CadQuery's offset2D "intersection"), each walked edge after edge
//       the way the wire runs (as BRepTools_WireExplorer walks a simple closed wire, which Gmsh's library does not
//       export), a line by its two ends and any other edge at max(8, ceil(length / 0.5 mm)) points evenly spaced
//       along its length: x y of every point in turn, and how many points each path has; its value is the number
//       of paths, or -1 when the file cannot be read
//   vy_occt_hlr(path, dx, dy, dz, xx, xy, xz, hidden, &xy, &counts)   the lines of a view of the shape in the
//       BREP file as std_drawing.project and blueprint.project_exact draw them: Open CASCADE's exact hidden-line
//       removal (HLRBRep_Algo) looking along (dx, dy, dz) with (xx, xy, xz) to the right, its visible sharp, smooth
//       and outline edges, then (when hidden is 1) its hidden sharp and outline edges, gathered as HLRBRep_HLRToShape
//       gathers them (which Gmsh's library does not export), each edge sampled to 0.01 mm; a path "@LIST" views
//       several parts together (an assembly drawing), LIST a file with a line "DX DY DZ PATH" for each, its solids
//       moved by (DX, DY, DZ)
//       (GCPnts_QuasiUniformDeflection) in the view's own x and y: x y of every point in turn, and how many points
//       each line has, negative for a hidden line; its value is the number of lines, or -1 when the file cannot be
//       read
//   vy_occt_faces(path, &nums, &counts)   what a blueprint's analysis (blueprint.analyse) asks of each face of the
//       solid in the BREP file, in the order Open CASCADE maps them: a cylinder as 1, its axis direction and point,
//       its radius, its parameters' bounds (umin umax vmin vmax) and its point at their middle; a cone as 2, its axis
//       direction and point, its half angle, its parameters' bounds and its points at the middle u and the least and
//       greatest v; a torus as 3 and its minor radius; any other face as 0: the numbers in turn, and how many each
//       face has, then 9 and the solid's exact box (xmin ymin zmin xmax ymax zmax); its value is the number of
//       groups, or -1 when the file cannot be read
//   vy_occt_probe(path, questions, &nums, &counts)   questions asked of the solid in the BREP file, one a line in the
//       file `questions`: "in X Y Z TOL" is 1 when the point is inside the solid (BRepClass3d_SolidClassifier), else
//       0; "hit X Y Z DX DY DZ LENGTH" is where the line from the point along the unit direction meets a face, up to
//       LENGTH, sorted (IntCurvesFace_ShapeIntersector, which Gmsh's library does not export, so each face's
//       intersector is asked in turn): the answers' numbers in turn and how many each has; its value is the number
//       of questions, or -1 when a file cannot be read
//   vy_occt_section(path, at_y, out, &xz, &counts)   the solid cut at y = at_y as blueprint.section_cut cuts it: the
//       half behind the cut written as BREP to `out`, and each ring of each cut face (outer and inner wires, each
//       edge sampled to 0.01 mm) as x z points; its value is the number of rings, or -1 when it cannot be cut
//   vy_occt_view(path, threads, out, &box)   a part meshed for `daponte view` (see the function)
//   vy_occt_offset(back, d, ok)   a sketch's outline offset as CadQuery's offset2D with "arc" joins offsets it:
//       the first face in Gmsh's current model (a scratch model the profile was drawn in) has its outer wire offset
//       by d (BRepOffsetAPI_MakeOffset, GeomAbs_Arc, the wire alone, as Wire.offset2D adds it) and made a face again;
//       the scratch model is removed, the model `back` made current again, and the face handed to it; its value is
//       the new face's tag, or -1 when the offset cannot be made (or ok is 0: the model is only put back)
//   vy_occt_offset_join(back, d, ok, arc)   the same with arc joins (arc 1) or with the sides run on to meet (arc 0, as
//       GeomAbs_Intersection), the top outline of a drafted extrude where the sides stay sharp
//   vy_occt_keep(k)   Gmsh's current model (a scratch model one section of a loft was drawn in) kept as section k, a
//       BREP file of this process's own in the temporary folder; 0 when written
//   vy_occt_loft(count, ruled)   a loft through the outer wires of the first faces of sections 0 to count - 1 as
//       CadQuery's makeLoft makes it (BRepOffsetAPI_ThruSections, a solid, ruled or not, with its own check of the
//       wires' compatibility, which splits edges so outlines of different numbers of edges match: Gmsh turns that
//       off), handed to Gmsh's current model; its value is the solid's tag, or -1 when it cannot be made
//   vy_occt_sweep()   cad.sweep(profile, along: path) as cad_shapes._swept_along makes it: the outer wire of the first
//       face of section 0 (the profile, kept with vy_occt_keep) swept along the wire of the edges of section 1 (the
//       open path, its edges joined in the order Gmsh wrote them), as CadQuery's Solid.sweep does it (vy_occt_pipe: the
//       profile kept where it is, corrected Frenet), each sharp corner mitred, else carried round as it is, else
//       rounded, the first valid solid kept and handed to Gmsh's current model; its value is the solid's tag, or -1
//       when it cannot be made
//   vy_occt_sweep_law(scale, t_in, t_out)   vy_occt_sweep with scale: (the profile scaled evenly along the path's one
//       edge to `scale` at its end, none when 0) and, when t_in or t_out is more than 0, a thin wall that thick inside
//       and outside the swept outline (cad_shapes.sweep_wall: each swept face offset both ways and carried on to meet
//       the others, the wall the regions they close that lie near enough to the swept faces); as vy_occt_sweep returns
//   vy_occt_hollow_faces(volume, cx, cy, cz, th, axis, sign, &tags)   cad_shapes.hollow_by_faces, the shell when the
//       part can be offset neither by its walls nor whole: each face but the open ones offset inward on its own and
//       carried on to meet the others, the regions inside the part further than th from its walls cut out; as
//       vy_occt_hollow returns
//   vy_occt_os_step(path, &tags)   Onshape's STEP read as onshape_features.offset_faces_read reads it (see the function)
//   vy_occt_import_gap(a, b, &nums)   how far apart two BREP files' faces lie (onshape_features.boundary_gap each way)
//   vy_occt_hollow(volume, cx, cy, cz, th, axis, sign, &tags)   CadQuery's shell when Open CASCADE's thick solid gives up
//       (cad_shapes._hollow): the solid of Gmsh's current model with that volume and centre, less its inward offset
//       by th (BRepOffsetAPI_MakeOffsetShape's simple offset, made a solid), the offset first carried out through
//       the side (axis 0, 1 or 2, sign 1 or -1; axis -1 closed) by joining it to itself moved past the part; the
//       result handed to the model; its value is the number of solids, their tags in `tags`, or -1 when it cannot
//       be made, is not valid, or is not one solid with no more than the part less the offset
//   vy_occt_bores(x, y, z, &nums)   the hole surfaces of the solid in Gmsh's current model, as std_cad._find_bore
//       reads them: each cylindrical face (in the order CadQuery's Faces() gives them) whose axis has no material on
//       it at the face's centre (a boss or a rounded edge has), as 8 numbers: a point of its axis, the axis's
//       direction, its radius and the face's distance from (x, y, z); its value is the number of faces, or -1 when
//       the model cannot be passed
//   vy_occt_outline(offset, &nums, &counts)   what std_cnc._outline reads of the solid in Gmsh's current model: the
//       face with the lowest centre (CadQuery's faces("<Z")), its outer wire offset by `offset` with arc joins
//       (offset2D "arc"), and each edge of that wire in the order CadQuery's Edges() gives them: 1 for a line, 2 for
//       a circle, 3 for any other curve, then its points at 0 and 1 of its length (positionAt), a circle's centre and
//       its point at half its length, another curve's points at k / n of its length for k = 0 to n, n = max(4,
//       ceil(length / 1 mm)) (x y each); the numbers in turn and how many each edge has; its value is the number of
//       edges, -1 when it cannot be made, or for an outline moved inward -2 when it falls into more than one piece
//       and -3 when nothing of it is left
//   vy_occt_root_fillet(r, solids, nbase, &tags)   cad.root_fillet as cad_shapes.root_fillet builds it: the solids of
//       Gmsh's current model named by volume and centre (4 numbers each; the first nbase the base, the rest the walls
//       in turn), each wall's root filleted on both sides by a swept rolling-ball section (BRepFill_PipeShell's sweep,
//       run here since Gmsh's library leaves that class out), and all fused into one solid handed to the model; its
//       value is the number of solids and their tags, or what failed: -1 the model, -2 an invalid result, -3 the
//       fuse, -7 a wall's outline not planar, -8 no closed outline, and for wall k -(10k + 4) no two parallel flat
//       sides, -(10k + 5) not meeting the base, -(10k + 6) its fillet not swept
//   vy_occt_round(back, r, ok)   cad.round_corners as cad_shapes._round_corners rounds a sketch: the first face in
//       Gmsh's current model (a scratch model the profile was drawn in) has each corner of its outer wire where the
//       outline turns by more than a degree rounded to radius r (Open CASCADE's 2-D fillet of the two edges there, in
//       turn round the wire), made a face again; the scratch model removed and the face handed to the model `back`;
//       its value is the face's tag, or -2 when no corner is sharp, -(1000 + n) when rounding n corners fails,
//       -(2000 + n) when it leaves no valid face, -1 when the profile cannot be read (or ok is 0)
//   vy_occt_chamfer(solid, d1, d2, angle, wx, wy, wz, points, &tags)   cad.chamfer of two distances (d2 > 0) or of a
//       distance and an angle (radians), as std_cad._uneven_chamfer makes it: the solid of Gmsh's current model with
//       this volume and centre (4 numbers), at each edge through one of the points (x y z each, within 1e-4 mm) d1
//       measured on the face whose outward normal at the edge's middle is nearest (wx, wy, wz), the result handed to
//       the model; its value is the number of solids and their tags, -1 when the model, a solid or an edge is not
//       found, or -2 when Open CASCADE cannot make the chamfer or it is not valid
//   vy_occt_props(&nums)   each solid of Gmsh's current model measured as std_cad.volume_props measures it: 17 numbers
//       a solid, Open CASCADE's own volume and centre (4, which Gmsh's getMass and getCenterOfMass give, so the
//       solid can be matched to its tag), then its volume, centre and matrix of inertia about the centre (4 + 9)
//       measured as std_cad.volume_props measures them. Open CASCADE's default Gauss rule, over a whole spline, can
//       be tens of percent out (a lofted blade 19% low, a thin spline outline 16%); its adaptive rule fixes the loft but can be far out the other way (the outline
//       93% high); splitting the shape at every knot first fixes both but can spoil a face (a filleted wheel 6%
//       light). Each fails on different shapes, so all three are measured and the middle volume's properties kept.
//       Its value is the number of solids, or -1 when the model cannot be passed
// The CAD worker links Gmsh, whose C API this header calls for the model it holds.
//
// Da Ponte includes a C header inside extern "C"; Open CASCADE is C++, so this one asks for C++ again.
#pragma once
extern "C++" {
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
#ifndef M_PI_2
#define M_PI_2 1.57079632679489661923
#endif
#ifndef M_PI_4
#define M_PI_4 0.78539816339744830962
#endif
#ifndef M_SQRT2
#define M_SQRT2 1.41421356237309504880
#endif
#ifndef M_SQRT1_2
#define M_SQRT1_2 0.70710678118654752440
#endif
#include <cstdint>
#include <cstdlib>
#include <vector>
#include <BRepTools.hxx>
#include <gp_Sphere.hxx>
#include <BRepBuilderAPI_MakePolygon.hxx>
#include <BRepTools_WireExplorer.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <BRepBndLib.hxx>
#include <BRepMesh_IncrementalMesh.hxx>
#include <Bnd_Box.hxx>
#include <Geom_Plane.hxx>
#include <TopExp_Explorer.hxx>
#include <cstdio>
#include <string>
#ifdef _WIN32
#include <process.h>
#define VY_OCCT_PID _getpid()
#else
#include <unistd.h>
#define VY_OCCT_PID getpid()
#endif
extern "C" {
#include <gmshc.h>
}
#include <Poly_Triangulation.hxx>
#include <TopExp.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Face.hxx>
#include <Interface_Static.hxx>
#include <STEPControl_Writer.hxx>
#include <StepBasic_Product.hxx>
#include <StepData_StepModel.hxx>
#include <TCollection_HAsciiString.hxx>
#include <array>
#include <map>
#include <algorithm>
#include <gp_Pnt2d.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <gp_Circ.hxx>
#include <BRepGProp.hxx>
#include <ShapeUpgrade_ShapeDivideContinuity.hxx>
#include <GeomAbs_Shape.hxx>
#include <BRepOffsetAPI_MakeOffset.hxx>
#include <GeomConvert_ApproxCurve.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_TrimmedCurve.hxx>
#include <TopoDS_Edge.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepOffsetAPI_ThruSections.hxx>
#include <BRepOffsetAPI_MakeOffsetShape.hxx>
#include <BRepOffset_MakeOffset.hxx>
#include <BRepPrimAPI_MakePrism.hxx>
#include <BRepBuilderAPI_NurbsConvert.hxx>
#include <ShapeFix_Solid.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepClass3d_SolidClassifier.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <gp_Cylinder.hxx>
#include <TopoDS_Shell.hxx>
#include <TopoDS_Solid.hxx>
#include <BRepAlgoAPI_Fuse.hxx>
#include <BRepBuilderAPI_Transform.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <gp_Trsf.hxx>
#include <gp_Vec.hxx>
#include <GCPnts_AbscissaPoint.hxx>
#include <GProp_GProps.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopoDS_Wire.hxx>
#include <cmath>
#include <HLRBRep_Algo.hxx>
#include <HLRBRep_Data.hxx>
#include <HLRBRep_EdgeData.hxx>
#include <HLRBRep_FaceIterator.hxx>
#include <HLRAlgo_EdgeIterator.hxx>
#include <HLRAlgo_Projector.hxx>
#include <HLRBRep.hxx>
#include <Geom2dAdaptor_Curve.hxx>
#include <GCPnts_QuasiUniformDeflection.hxx>
#include <Geom2d_Curve.hxx>
#include <gp_Ax2.hxx>
#include <gp_Ax3.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepClass3d_SolidClassifier.hxx>
#include <IntCurvesFace_Intersector.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <TopLoc_Location.hxx>
#include <BRepAlgoAPI_Cut.hxx>
#include <gp_Lin.hxx>
#include <gp_Cylinder.hxx>
#include <gp_Cone.hxx>
#include <gp_Torus.hxx>
#include <chrono>
#include <filesystem>
#include <tuple>
#include <algorithm>
#include <fstream>
#include <sstream>
#include <array>
#include <cstring>
#include <GeomAPI_ProjectPointOnSurf.hxx>
#include <Standard_Failure.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <TopTools_ListIteratorOfListOfShape.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Vertex.hxx>
#include <gp_Vec.hxx>
#include <gp.hxx>

struct vy_occt_tie;
static inline void vy_occt_ties_settled(const std::vector<gp_Pnt>& xyz, const std::vector<gp_Pnt2d>& uv,
                                        std::vector<std::array<int, 3>>& tris, const std::vector<vy_occt_tie>* known);
static inline int64_t vy_occt_tessellate_as(const char* path, double tolerance, double angular, bool absolute, double** xyz,
                                            size_t* nxyz, int64_t** tris, size_t* ntris) {
    std::vector<double> nodes;
    std::vector<int64_t> corners;
    TopoDS_Shape shape;
    BRep_Builder builder;
    bool read = BRepTools::Read(shape, path, builder);
    if (read) {
        if (absolute) BRepMesh_IncrementalMesh(shape, tolerance, Standard_False, angular, Standard_False);
        else if (!BRepTools::Triangulation(shape, tolerance)) BRepMesh_IncrementalMesh(shape, tolerance, Standard_True, angular);
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(shape, TopAbs_FACE, faces);
        int64_t offset = 0;
        for (int k = 1; k <= faces.Extent(); ++k) {
            const TopoDS_Face& face = TopoDS::Face(faces(k));
            TopLoc_Location loc;
            Handle(Poly_Triangulation) poly = BRep_Tool::Triangulation(face, loc);
            if (poly.IsNull()) continue;
            gp_Trsf trsf = loc.Transformation();
            bool reverse = face.Orientation() == TopAbs_REVERSED;
            for (int i = 1; i <= poly->NbNodes(); ++i) {
                gp_Pnt p = poly->Node(i).Transformed(trsf);
                nodes.push_back(p.X());
                nodes.push_back(p.Y());
                nodes.push_back(p.Z());
            }
            std::vector<std::array<int, 3>> tris;
            for (int i = 1; i <= poly->NbTriangles(); ++i) {
                int n1, n2, n3;
                poly->Triangle(i).Get(n1, n2, n3);
                if (reverse) std::swap(n2, n3);
                tris.push_back({n1, n2, n3});
            }
            if (absolute && poly->HasUVNodes()) {
                // every tied diagonal settled as the STL writer settles it (std_cad.triangles), so a toolpath that
                // follows the mesh (cad.drop, std.mill3d) is the same whichever Open CASCADE meshed it
                std::vector<gp_Pnt> xyz(poly->NbNodes() + 1);
                std::vector<gp_Pnt2d> uv(poly->NbNodes() + 1);
                for (int i = 1; i <= poly->NbNodes(); ++i) { xyz[i] = poly->Node(i).Transformed(trsf); uv[i] = poly->UVNode(i); }
                vy_occt_ties_settled(xyz, uv, tris, nullptr);
            }
            for (const auto& tri : tris) for (int n : tri) corners.push_back(n + offset - 1);
            offset += poly->NbNodes();
        }
    }
    *nxyz = nodes.size();
    *xyz = (double*)std::malloc((nodes.size() ? nodes.size() : 1) * sizeof(double));
    for (size_t i = 0; i < nodes.size(); ++i) (*xyz)[i] = nodes[i];
    *ntris = corners.size();
    *tris = (int64_t*)std::malloc((corners.size() ? corners.size() : 1) * sizeof(int64_t));
    for (size_t i = 0; i < corners.size(); ++i) (*tris)[i] = corners[i];
    return read ? (int64_t)(corners.size() / 3) : -1;
}
static inline int64_t vy_occt_tessellate(const char* path, double tolerance, double angular, double** xyz, size_t* nxyz,
                                         int64_t** tris, size_t* ntris) {
    return vy_occt_tessellate_as(path, tolerance, angular, false, xyz, nxyz, tris, ntris);
}
// vy_occt_tessellate_exact: meshed afresh with the tolerance absolute, in mm (as std_cad.triangles meshes a part for
// cad.drop): no point of a face further than the tolerance from its triangles
static inline int64_t vy_occt_tessellate_exact(const char* path, double tolerance, double angular, double** xyz, size_t* nxyz,
                                               int64_t** tris, size_t* ntris) {
    return vy_occt_tessellate_as(path, tolerance, angular, true, xyz, nxyz, tris, ntris);
}
static inline void vy_occt_put_float(std::FILE* f, double x) {
    float v = (float)x;
    std::fwrite(&v, sizeof v, 1, f);
}

/* A face's triangles with every tied diagonal settled the same way, whichever the mesher took (std_cad._ties_settled,
   step for step): on a regular grid in a face's parameters each cell is a rectangle there, both its diagonals are as
   good, and the Open CASCADE inside Gmsh and CadQuery's take different ones. Each pair of triangles whose diagonal
   ties in (u, v) (their smallest angles within 1e-9 rad) gets the diagonal whose lower end (corners compared by x,
   y, z rounded half to even to 1e-6 mm) comes first; the edges are visited in that order (stably, first seen
   first); the winding is kept and each triangle turned at most once. Nodes and uv are counted from 1. */
static inline double vy_occt_uv_angle(const gp_Pnt2d& p, const gp_Pnt2d& q, const gp_Pnt2d& r) {
    auto at = [](const gp_Pnt2d& a, const gp_Pnt2d& b, const gp_Pnt2d& c) {
        double ux = b.X() - a.X(), uy = b.Y() - a.Y(), vx = c.X() - a.X(), vy = c.Y() - a.Y();
        double d = std::sqrt((ux * ux + uy * uy) * (vx * vx + vy * vy));
        return d > 1e-300 ? std::acos(std::max(-1.0, std::min(1.0, (ux * vx + uy * vy) / d))) : 0.0;
    };
    return std::min(std::min(at(p, q, r), at(q, r, p)), at(r, p, q));
}

/* The shared edges of a face's triangles whose two diagonals tie in (u, v), in the order first met
   (std_cad._tie_candidates): they depend on the parameters alone, so a part placed many times finds them once. */
struct vy_occt_tie { int a, b, k1, k2, c, d; };

static inline std::vector<vy_occt_tie> vy_occt_tie_candidates(const std::vector<gp_Pnt2d>& uv, const std::vector<std::array<int, 3>>& tris) {
    std::map<std::pair<int, int>, std::vector<int>> edges;
    std::vector<std::pair<int, int>> seen;  // in the order first met, as a Python dict keeps them
    for (size_t k = 0; k < tris.size(); ++k) {
        for (int e = 0; e < 3; ++e) {
            int a = tris[k][e], b = tris[k][(e + 1) % 3];
            std::pair<int, int> ab(std::min(a, b), std::max(a, b));
            auto it = edges.find(ab);
            if (it == edges.end()) { edges[ab] = {(int)k}; seen.push_back(ab); } else { it->second.push_back((int)k); }
        }
    }
    std::vector<vy_occt_tie> out;
    for (const auto& ab : seen) {
        const std::vector<int>& ks = edges[ab];
        if (ks.size() != 2) continue;
        int a = ab.first, b = ab.second, k1 = ks[0], k2 = ks[1];
        int c = -1, d = -1;
        for (int x : tris[k1]) if (x != a && x != b) { c = x; break; }
        for (int x : tris[k2]) if (x != a && x != b) { d = x; break; }
        if (c < 0 || d < 0 || c == d) continue;
        double now = std::min(vy_occt_uv_angle(uv[a], uv[b], uv[c]), vy_occt_uv_angle(uv[a], uv[b], uv[d]));
        double other = std::min(vy_occt_uv_angle(uv[c], uv[d], uv[a]), vy_occt_uv_angle(uv[c], uv[d], uv[b]));
        if (std::fabs(other - now) <= 1e-9) out.push_back({a, b, k1, k2, c, d});
    }
    return out;
}

static inline void vy_occt_ties_settled(const std::vector<gp_Pnt>& xyz, const std::vector<gp_Pnt2d>& uv,
                                        std::vector<std::array<int, 3>>& tris, const std::vector<vy_occt_tie>* known) {
    auto key = [&](int i) {
        return std::array<double, 3>{std::nearbyint(xyz[i].X() * 1e6), std::nearbyint(xyz[i].Y() * 1e6), std::nearbyint(xyz[i].Z() * 1e6)};
    };
    std::vector<vy_occt_tie> found;
    if (known == nullptr) { found = vy_occt_tie_candidates(uv, tris); known = &found; }
    // only a tied edge can be turned, and which are turned depends only on the tied edges before it in this order
    std::vector<std::pair<std::pair<std::array<double, 3>, std::array<double, 3>>, size_t>> order;
    for (size_t s = 0; s < known->size(); ++s) {
        std::array<double, 3> ka = key((*known)[s].a), kb = key((*known)[s].b);
        order.push_back({std::make_pair(std::min(ka, kb), std::max(ka, kb)), s});
    }
    std::stable_sort(order.begin(), order.end(), [](const auto& x, const auto& y) { return x.first < y.first; });
    std::vector<bool> turned(tris.size(), false);
    for (const auto& o : order) {
        const vy_occt_tie& e = (*known)[o.second];
        if (turned[e.k1] || turned[e.k2] || !(std::min(key(e.c), key(e.d)) < std::min(key(e.a), key(e.b)))) continue;
        std::array<int, 3> t1 = tris[e.k1];
        int i = t1[0] == e.c ? 0 : (t1[1] == e.c ? 1 : 2);
        int x = t1[(i + 1) % 3], y = t1[(i + 2) % 3];  // t1 reads c, x, y: (x, y) the edge it shares with the other
        tris[e.k1] = {e.c, x, e.d};
        tris[e.k2] = {e.d, y, e.c};
        turned[e.k1] = true;
        turned[e.k2] = true;
    }
}

static inline int64_t vy_occt_write_stl(const char* path, const char* out, double tolerance, double angular) {
    BRep_Builder builder;
    std::vector<TopoDS_Shape> shapes;
    std::vector<bool> first;  // whether a shape is the first placed of its part's file (the one meshed)
    if (path[0] == '@') {
        // an assembly: a line "M00 M01 M02 M03 M10 ... M23 PATH" for each instance, its part's solids placed by the
        // 3x4 transform (rows, mm) and meshed where they stand, as CadQuery meshes the compound of placed parts
        std::ifstream in(path + 1);
        if (!in.good()) return -1;
        // each part's file read once: its instances share its shape, so it is meshed once and its faces worked out
        // once however many copies stand in the assembly (as std_assembly.place shares a definition's shape)
        std::map<std::string, TopoDS_Shape> read;
        std::string line;
        while (std::getline(in, line)) {
            std::istringstream words(line);
            double m[12];
            int got = 0;
            while (got < 12 && (words >> m[got])) ++got;
            if (got < 12) continue;
            std::string file;
            std::getline(words >> std::ws, file);
            if (!file.empty() && file.back() == '\r') file.pop_back();
            auto known = read.find(file);
            first.push_back(known == read.end());
            if (known == read.end()) {
                TopoDS_Shape fresh;
                if (!BRepTools::Read(fresh, file.c_str(), builder)) return -1;
                known = read.emplace(file, fresh).first;
            }
            TopoDS_Shape one = known->second;
            // the placement as an axis system (SetValues would find a scale a rounding off 1, which Moved refuses)
            gp_Ax3 ax(gp_Pnt(m[3], m[7], m[11]), gp_Dir(m[2], m[6], m[10]), gp_Dir(m[0], m[4], m[8]));
            if (ax.YDirection().XYZ().Dot(gp_XYZ(m[1], m[5], m[9])) < 0) ax.YReverse();  // a mirror image
            gp_Trsf t;
            t.SetTransformation(ax, gp_Ax3());
            shapes.push_back(one.Moved(TopLoc_Location(t)));
        }
    } else {
        TopoDS_Shape shape;
        if (!BRepTools::Read(shape, path, builder)) return -1;
        shapes.push_back(shape);
        first.push_back(true);
    }
    std::vector<gp_Pnt> corners;  // three per triangle, as StlAPI_Writer orders them
    std::map<std::pair<const void*, bool>, std::vector<vy_occt_tie>> ties;  // each face's tied edges, by its mesh
    for (size_t at_shape = 0; at_shape < shapes.size(); ++at_shape) {
    const TopoDS_Shape& shape = shapes[at_shape];
    // meshed where the first copy stands, once: the copies after it share its faces, as CadQuery meshes the
    // compound of the placed parts (meshing a copy again could make the face a new mesh)
    if (first[at_shape]) BRepMesh_IncrementalMesh(shape, tolerance, Standard_True, angular, Standard_True);
    for (TopExp_Explorer ex(shape, TopAbs_FACE); ex.More(); ex.Next()) {
        const TopoDS_Face& face = TopoDS::Face(ex.Current());
        TopLoc_Location loc;
        Handle(Poly_Triangulation) poly = BRep_Tool::Triangulation(face, loc);
        if (poly.IsNull()) continue;
        gp_Trsf trsf = loc.Transformation();
        bool reverse = face.Orientation() == TopAbs_REVERSED;
        std::vector<gp_Pnt> xyz(poly->NbNodes() + 1);
        std::vector<gp_Pnt2d> uv(poly->NbNodes() + 1);
        for (int i = 1; i <= poly->NbNodes(); ++i) {
            xyz[i] = poly->Node(i).Transformed(trsf);
            if (poly->HasUVNodes()) uv[i] = poly->UVNode(i);
        }
        std::vector<std::array<int, 3>> tris;
        for (int i = 1; i <= poly->NbTriangles(); ++i) {
            int n1, n2, n3;
            poly->Triangle(i).Get(n1, n2, n3);
            if (reverse) std::swap(n2, n3);
            tris.push_back({n1, n2, n3});
        }
        if (poly->HasUVNodes()) {  // the same file as std_cad.write_stl
            std::pair<const void*, bool> at((const void*)poly.get(), reverse);
            auto tied = ties.find(at);
            if (tied == ties.end()) tied = ties.emplace(at, vy_occt_tie_candidates(uv, tris)).first;
            vy_occt_ties_settled(xyz, uv, tris, &tied->second);
        }
        for (const auto& tri : tris) for (int n : tri) corners.push_back(xyz[n]);
    }
    }
    {
        // in one order whichever mesher made them (std_cad._in_order): each triangle turned to start at its lowest
        // corner (x, y, z rounded half to even to 1e-6 mm, the winding kept), then all sorted by their corners
        auto key = [](const gp_Pnt& p) {
            return std::array<double, 3>{std::nearbyint(p.X() * 1e6), std::nearbyint(p.Y() * 1e6), std::nearbyint(p.Z() * 1e6)};
        };
        // each coordinate to 1e-9 mm (half to even), so a point the two math libraries put a few 1e-13 mm off
        // zero, or off each other, is written the same
        // (+ 0.0: a -0.0 written as 0.0, as Python's round gives a whole number, which has no sign)
        for (gp_Pnt& p : corners) p.SetCoord(std::nearbyint(p.X() * 1e9) / 1e9 + 0.0, std::nearbyint(p.Y() * 1e9) / 1e9 + 0.0, std::nearbyint(p.Z() * 1e9) / 1e9 + 0.0);
        std::vector<std::pair<std::array<std::array<double, 3>, 3>, std::array<gp_Pnt, 3>>> turned;
        for (size_t t = 0; t + 2 < corners.size(); t += 3) {
            std::array<std::array<double, 3>, 3> ks = {key(corners[t]), key(corners[t + 1]), key(corners[t + 2])};
            int i = 0;
            if (ks[1] < ks[i]) i = 1;
            if (ks[2] < ks[i]) i = 2;
            turned.push_back({{ks[i], ks[(i + 1) % 3], ks[(i + 2) % 3]}, {corners[t + i], corners[t + (i + 1) % 3], corners[t + (i + 2) % 3]}});
        }
        std::stable_sort(turned.begin(), turned.end(), [](const auto& x, const auto& y) { return x.first < y.first; });
        corners.clear();
        for (const auto& kt : turned) for (const gp_Pnt& p : kt.second) corners.push_back(p);
    }
    std::FILE* f = std::fopen(out, "wb");
    if (f == nullptr) return -1;
    char header[80] = {0};
    const char* said = "STL Exported by Open CASCADE Technology [dev.opencascade.org]";
    for (size_t i = 0; said[i] != 0 && i < 80; ++i) header[i] = said[i];
    std::fwrite(header, 1, 80, f);
    uint32_t count = (uint32_t)(corners.size() / 3);
    std::fwrite(&count, sizeof count, 1, f);
    for (size_t t = 0; t + 2 < corners.size(); t += 3) {
        // each normal from the corners as written (32-bit), as std_cad.write_stl takes it
        auto as32 = [](const gp_Pnt& q) { return gp_XYZ((double)(float)q.X(), (double)(float)q.Y(), (double)(float)q.Z()); };
        gp_XYZ a = as32(corners[t]), b = as32(corners[t + 1]), c = as32(corners[t + 2]);
        gp_XYZ n = (b - a) ^ (c - a);
        double m = n.Modulus();
        if (m > gp::Resolution()) n /= m; else n.SetCoord(0.0, 0.0, 0.0);
        vy_occt_put_float(f, n.X()); vy_occt_put_float(f, n.Y()); vy_occt_put_float(f, n.Z());
        for (const gp_XYZ& p : {a, b, c}) { vy_occt_put_float(f, p.X()); vy_occt_put_float(f, p.Y()); vy_occt_put_float(f, p.Z()); }
        uint16_t attribute = 0;
        std::fwrite(&attribute, sizeof attribute, 1, f);
    }
    bool ok = std::fclose(f) == 0;
    return ok ? (int64_t)count : -1;
}

/* What a product Open CASCADE named "Open CASCADE STEP translator 7.8 1.2" is called in a part's STEP, as
   std_cad.step_product_name names it: the part's name for the part ("... 1"), NAME_body2 for its body "1.2", and
   NAME_body2_3 for "1.2.3". */
static inline std::string vy_occt_product_name(const std::string& was, const std::string& name) {
    size_t sp = was.rfind(' ');
    std::string tail = sp == std::string::npos ? was : was.substr(sp + 1);
    size_t dot = tail.find('.');
    if (dot == std::string::npos) return name;
    std::string rest = tail.substr(dot + 1);
    for (char& c : rest)
        if (c == '.') c = '_';
    return name + "_body" + rest;
}

/* vy_occt_write_step(path, out, name): see the top of this header; with a name, every product named after the part
   (vy_occt_product_name), so two parts' files opened together do not share part names. */
static inline int64_t vy_occt_write_step(const char* path, const char* out, const char* name) {
    TopoDS_Shape shape;
    BRep_Builder builder;
    if (!BRepTools::Read(shape, path, builder)) return -1;
    STEPControl_Writer writer;
    Interface_Static::SetIVal("write.surfacecurve.mode", 1);
    Interface_Static::SetIVal("write.precision.mode", 0);
    Interface_Static::SetCVal("xstep.cascade.unit", "MM");
    Interface_Static::SetCVal("write.step.unit", "MM");
    if (writer.Transfer(shape, STEPControl_AsIs) != IFSelect_RetDone) return -1;
    if (name != nullptr && name[0] != 0) {
        Handle(StepData_StepModel) model = writer.Model();
        const std::string prefix = "Open CASCADE STEP translator";
        for (Standard_Integer i = 1; i <= model->NbEntities(); ++i) {
            Handle(StepBasic_Product) p = Handle(StepBasic_Product)::DownCast(model->Value(i));
            if (p.IsNull() || p->Name().IsNull()) continue;
            std::string was = p->Name()->ToCString();
            if (was.compare(0, prefix.size(), prefix) != 0) continue;
            Handle(TCollection_HAsciiString) n = new TCollection_HAsciiString(vy_occt_product_name(was, name).c_str());
            p->SetName(n);
            p->SetId(n);
        }
    }
    return writer.Write(out) == IFSelect_RetDone ? 0 : -1;
}

static inline std::string vy_occt_scratch(const char* what) {
    const char* tmp = std::getenv("TEMP");
    if (tmp == nullptr) tmp = std::getenv("TMPDIR");
#ifndef _WIN32
    if (tmp == nullptr) tmp = "/tmp";
#endif
    return std::string(tmp != nullptr ? tmp : ".") + "/vy_" + what + "_" + std::to_string((long long)VY_OCCT_PID) + ".brep";
}

/* A shape this worker made, handed to Gmsh's current model (its highest dimension only). Elsewhere Gmsh's library
   carries the Open CASCADE this worker links, so the shape goes over by pointer; Gmsh's Linux builds hide their Open
   CASCADE, so there the worker links one of its own and the shape goes over as a BREP file, which keeps every
   number. */
static inline void vy_occt_import(const TopoDS_Shape& shape, int** dim_tags, size_t* n, int* ierr) {
#if defined(__linux__)
    std::string path = vy_occt_scratch("import");
    if (!BRepTools::Write(shape, path.c_str())) { *ierr = 1; *dim_tags = nullptr; *n = 0; return; }
    gmshModelOccImportShapes(path.c_str(), dim_tags, n, 1, "brep", ierr);
    std::remove(path.c_str());
#else
    gmshModelOccImportShapesNativePointer(&shape, dim_tags, n, 1, ierr);
#endif
}

// vy_occt_clock(): milliseconds on a steady clock, to tell which shapes took long to make
static inline double vy_occt_clock() {
    return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

// vy_occt_shelf_put(path): Gmsh's current model written to path as BREP, whole or not at all (written beside it under
// this process's own name and moved into place). Before the first one a process writes, the oldest files of the folder
// are removed when it holds more than 400 MB, until it holds 300.
static inline int64_t vy_occt_shelf_put(const char* path) {
    namespace fs = std::filesystem;
    std::error_code ec;
    fs::path at = fs::u8path(path);
    static bool looked = false;
    if (!looked) {
        looked = true;
        std::vector<std::tuple<fs::file_time_type, std::uintmax_t, fs::path>> files;
        std::uintmax_t total = 0;
        for (fs::directory_iterator it(at.parent_path(), ec), end; !ec && it != end; it.increment(ec)) {
            std::error_code e2;
            std::uintmax_t size = it->file_size(e2);
            fs::file_time_type when = it->last_write_time(e2);
            if (e2) continue;
            total += size;
            files.emplace_back(when, size, it->path());
        }
        if (total > 400000000u) {
            std::sort(files.begin(), files.end());
            for (const auto& f : files) {
                if (total <= 300000000u) break;
                std::error_code e2;
                if (fs::remove(std::get<2>(f), e2)) total -= std::get<1>(f);
            }
        }
    }
    fs::path own = at.parent_path() / (at.stem().string() + "." + std::to_string((long long)VY_OCCT_PID) + ".brep");
    int ierr = 0;
    gmshWrite(own.u8string().c_str(), &ierr);
    if (ierr == 0) {
        fs::rename(own, at, ec);
        if (!ec) return 0;
    }
    std::error_code e2;
    fs::remove(own, e2);
    return -1;
}

// vy_occt_shelf_get(path, &tags): the shape kept there handed to Gmsh's current model; how many solids, and their
// tags (0 when the file is not there or cannot be read, and the shape is made again). Its time is set to now, so the
// ones in use are the last to be removed.
static inline int64_t vy_occt_shelf_get(const char* path, int64_t** tags, size_t* ntags) {
    *ntags = 0;
    *tags = (int64_t*)std::malloc(sizeof(int64_t));
    TopoDS_Shape shape;
    try {
        std::ifstream in(std::filesystem::u8path(path), std::ios::binary);
        if (!in) return 0;
        BRep_Builder builder;
        BRepTools::Read(shape, in, builder);
    } catch (...) {
        return 0;
    }
    if (shape.IsNull()) return 0;
    int ierr = 0;
    int* dim_tags = nullptr;
    size_t n = 0;
    vy_occt_import(shape, &dim_tags, &n, &ierr);
    std::vector<int64_t> made;
    for (size_t k = 0; k + 1 < n; k += 2)
        if (dim_tags[k] == 3) made.push_back(dim_tags[k + 1]);
    if (dim_tags != nullptr) gmshFree(dim_tags);
    if (ierr != 0 || made.empty()) return 0;
    std::error_code ec;
    std::filesystem::last_write_time(std::filesystem::u8path(path), std::filesystem::file_time_type::clock::now(), ec);
    std::free(*tags);
    *tags = (int64_t*)std::malloc(made.size() * sizeof(int64_t));
    std::copy(made.begin(), made.end(), *tags);
    *ntags = made.size();
    return (int64_t)made.size();
}

static inline int64_t vy_occt_curved_bounds(double** box, size_t* nbox) {
    *nbox = 6;
    *box = (double*)std::malloc(6 * sizeof(double));
    for (int i = 0; i < 6; ++i) (*box)[i] = 0.0;
    std::string path = vy_occt_scratch("bounds");
    int ierr = 0;
    gmshWrite(path.c_str(), &ierr);
    TopoDS_Shape shape;
    BRep_Builder builder;
    bool read = ierr == 0 && BRepTools::Read(shape, path.c_str(), builder);
    std::remove(path.c_str());
    if (!read) return -1;
    Bnd_Box b;
    int64_t solids = 0;
    for (TopExp_Explorer ex(shape, TopAbs_SOLID); ex.More(); ex.Next()) {
        ++solids;
        for (TopExp_Explorer f(ex.Current(), TopAbs_FACE); f.More(); f.Next()) {
            Handle(Geom_Surface) surface = BRep_Tool::Surface(TopoDS::Face(f.Current()));
            if (!surface.IsNull() && !surface->IsKind(STANDARD_TYPE(Geom_Plane))) BRepBndLib::AddOptimal(f.Current(), b);
        }
        for (TopExp_Explorer e(ex.Current(), TopAbs_EDGE); e.More(); e.Next()) {
            // a degenerated edge (a cone's tip) has no curve of its own to box
            const TopoDS_Edge& edge = TopoDS::Edge(e.Current());
            if (!BRep_Tool::Degenerated(edge) && (new BRepAdaptor_Curve(edge))->GetType() != GeomAbs_Line) BRepBndLib::AddOptimal(edge, b);
        }
    }
    if (b.IsVoid()) *nbox = 0;
    else b.Get((*box)[0], (*box)[1], (*box)[2], (*box)[3], (*box)[4], (*box)[5]);
    return solids;
}
static inline int64_t vy_occt_offset_join(const char* back, double d, int64_t ok, int64_t arc) {
    int ierr = 0;
    TopoDS_Shape made;
    if (ok) {
        std::string in = vy_occt_scratch("offset_in");
        gmshWrite(in.c_str(), &ierr);
        TopoDS_Shape shape;
        BRep_Builder builder;
        bool read = ierr == 0 && BRepTools::Read(shape, in.c_str(), builder);
        std::remove(in.c_str());
        TopExp_Explorer fx(shape, TopAbs_FACE);
        if (read && fx.More()) {
            TopoDS_Wire outer = BRepTools::OuterWire(TopoDS::Face(fx.Current()));
            BRepOffsetAPI_MakeOffset* mo = new BRepOffsetAPI_MakeOffset();
            mo->Init(arc ? GeomAbs_Arc : GeomAbs_Intersection);
            mo->AddWire(outer);
            try {
                mo->Perform(d);
                if (mo->IsDone()) {
                    TopoDS_Shape s = mo->Shape();
                    if (!s.IsNull() && s.ShapeType() == TopAbs_COMPOUND) {
                        TopoDS_Iterator it(s);
                        s = it.More() ? it.Value() : TopoDS_Shape();
                    }
                    if (!s.IsNull() && s.ShapeType() == TopAbs_WIRE) {
                        // each offset curve (the offset of a spline) made a B-spline in its edge, lines and arcs
                        // kept, as cad_shapes._plain_curves does: a solid swept from an offset curve does not come
                        // back from STEP. Gmsh's library leaves out BRepBuilderAPI_NurbsConvert, so the curve is
                        // approximated (to 1e-7 mm, C2) and put in place in the edge, over the same range
                        BRep_Builder eb;
                        for (TopExp_Explorer ex(s, TopAbs_EDGE); ex.More(); ex.Next()) {
                            TopoDS_Edge e = TopoDS::Edge(ex.Current());
                            TopLoc_Location loc;
                            Standard_Real f = 0, l = 0;
                            Handle(Geom_Curve) c = BRep_Tool::Curve(e, loc, f, l);
                            if (c.IsNull()) continue;
                            Handle(Geom_Curve) basis = c;
                            if (basis->IsKind("Geom_TrimmedCurve"))
                                basis = static_cast<Geom_TrimmedCurve*>(basis.get())->BasisCurve();
                            if (!basis->IsKind("Geom_OffsetCurve")) continue;
                            Handle(Geom_Curve) piece = new Geom_TrimmedCurve(c, f, l);
                            GeomConvert_ApproxCurve* ap = new GeomConvert_ApproxCurve(piece, 1e-7, GeomAbs_C2, 200, 14);
                            if (!ap->HasResult()) continue;
                            Handle(Geom_BSplineCurve) bs = ap->Curve();
                            eb.UpdateEdge(e, bs, loc, BRep_Tool::Tolerance(e));
                            eb.Range(e, bs->FirstParameter(), bs->LastParameter(), Standard_True);
                        }
                        BRepBuilderAPI_MakeFace* mf = new BRepBuilderAPI_MakeFace(TopoDS::Wire(s), Standard_True);
                        if (mf->IsDone()) made = mf->Face();
                        if (!made.IsNull() && d < 0) {
                            // an inset that closes the outline up turns it inside out: what is left must lie at least
                            // -d inside the outline's box (cad_shapes._inset_fits)
                            Bnd_Box was, got;
                            BRepBndLib::AddOptimal(outer, was, Standard_False, Standard_False);
                            BRepBndLib::AddOptimal(made, got, Standard_False, Standard_False);
                            double a0, a1, a2, a3, a4, a5, b0, b1, b2, b3, b4, b5;
                            was.Get(a0, a1, a2, a3, a4, a5);
                            got.Get(b0, b1, b2, b3, b4, b5);
                            double tol = 1e-6 * std::max(1.0, std::max(a3 - a0, a4 - a1));
                            if (b0 < a0 - d - tol || b3 > a3 + d + tol || b1 < a1 - d - tol || b4 > a4 + d + tol
                                || b3 - b0 <= tol || b4 - b1 <= tol)
                                made = TopoDS_Shape();
                        }
                    }
                }
            } catch (...) {
            }
        }
    }
    gmshModelRemove(&ierr);
    gmshModelSetCurrent(back, &ierr);
    if (made.IsNull()) return -1;
    int* dim_tags = nullptr;
    size_t n = 0;
    vy_occt_import(made, &dim_tags, &n, &ierr);
    int64_t tag = -1;
    for (size_t k = 0; k + 1 < n; k += 2)
        if (dim_tags[k] == 2 && tag < 0) tag = dim_tags[k + 1];
    if (dim_tags != nullptr) gmshFree(dim_tags);
    return ierr == 0 ? tag : -1;
}
static inline int64_t vy_occt_offset(const char* back, double d, int64_t ok) { return vy_occt_offset_join(back, d, ok, 1); }
static inline int64_t vy_occt_keep(int64_t k) {
    int ierr = 0;
    std::string path = vy_occt_scratch(("section" + std::to_string((long long)k)).c_str());
    gmshWrite(path.c_str(), &ierr);
    return ierr == 0 ? 0 : -1;
}
static inline int64_t vy_occt_loft(int64_t count, int64_t ruled) {
    BRepOffsetAPI_ThruSections* ts = new BRepOffsetAPI_ThruSections(Standard_True, ruled ? Standard_True : Standard_False);
    bool ok = true;
    for (int64_t k = 0; k < count; ++k) {
        std::string path = vy_occt_scratch(("section" + std::to_string((long long)k)).c_str());
        TopoDS_Shape shape;
        BRep_Builder builder;
        bool read = BRepTools::Read(shape, path.c_str(), builder);
        std::remove(path.c_str());
        TopExp_Explorer fx(shape, TopAbs_FACE);
        if (!read || !fx.More()) {
            ok = false;
            continue;
        }
        ts->AddWire(BRepTools::OuterWire(TopoDS::Face(fx.Current())));
    }
    if (!ok) return -1;
    TopoDS_Shape made;
    try {
        ts->Build();
        if (ts->IsDone()) made = ts->Shape();
    } catch (...) {
    }
    if (made.IsNull()) return -1;
    int ierr = 0;
    int* dim_tags = nullptr;
    size_t n = 0;
    vy_occt_import(made, &dim_tags, &n, &ierr);
    int64_t tag = -1;
    for (size_t k = 0; k + 1 < n; k += 2)
        if (dim_tags[k] == 3 && tag < 0) tag = dim_tags[k + 1];
    if (dim_tags != nullptr) gmshFree(dim_tags);
    return ierr == 0 ? tag : -1;
}
// a shape's volume properties, the middle of three measurements (see vy_occt_props; std_cad.volume_props alike)
static inline void vy_occt_split_props(const TopoDS_Shape& s, GProp_GProps& props) {
    GProp_GProps plain, adaptive, split;
    BRepGProp::VolumeProperties(s, plain);
    BRepGProp::VolumeProperties(s, adaptive, 1.0e-7, Standard_False, Standard_False);
    // Made with new and deleted through its base: Gmsh's Windows library exports the class's constructor but not
    // its vtable, which a destructor called here (on the stack) would name.
    ShapeUpgrade_ShapeDivideContinuity* divide = new ShapeUpgrade_ShapeDivideContinuity(s);
    divide->SetBoundaryCriterion(GeomAbs_C3);
    divide->SetPCurveCriterion(GeomAbs_C3);
    divide->SetSurfaceCriterion(GeomAbs_C3);
    divide->Perform();
    TopoDS_Shape pieces = divide->Result();
    delete static_cast<ShapeUpgrade_ShapeDivide*>(divide);
    BRepGProp::VolumeProperties(pieces.IsNull() ? s : pieces, split);
    double va = plain.Mass(), vb = adaptive.Mass(), vc = split.Mass();
    // the plain rule when it agrees with another to 1e-9 (std_cad.middle), so rounding does not choose
    auto near = [](double x, double y) { return std::fabs(x - y) <= 1e-9 * std::max(std::fabs(x), std::fabs(y)); };
    if (near(va, vb) || near(va, vc) || (std::min(vb, vc) <= va && va <= std::max(vb, vc))) props = plain;
    else if (near(vb, vc) || (std::min(va, vc) <= vb && vb <= std::max(va, vc))) props = adaptive;
    else props = split;
}
// vy_occt_props(&nums): see the top of this header
static inline int64_t vy_occt_props(double** nums, size_t* nnums) {
    *nnums = 0;
    *nums = (double*)std::malloc(sizeof(double));
    std::string path = vy_occt_scratch("props");
    int ierr = 0;
    gmshWrite(path.c_str(), &ierr);
    TopoDS_Shape shape;
    BRep_Builder builder;
    bool read = ierr == 0 && BRepTools::Read(shape, path.c_str(), builder);
    std::remove(path.c_str());
    if (!read) return -1;
    std::vector<double> out;
    int64_t solids = 0;
    for (TopExp_Explorer ex(shape, TopAbs_SOLID); ex.More(); ex.Next()) {
        ++solids;
        GProp_GProps own, split;
        BRepGProp::VolumeProperties(ex.Current(), own);
        vy_occt_split_props(ex.Current(), split);
        gp_Pnt c0 = own.CentreOfMass(), c = split.CentreOfMass();
        gp_Mat m = split.MatrixOfInertia();
        double row[8] = {own.Mass(), c0.X(), c0.Y(), c0.Z(), split.Mass(), c.X(), c.Y(), c.Z()};
        out.insert(out.end(), row, row + 8);
        for (int i = 1; i <= 3; ++i)
            for (int j = 1; j <= 3; ++j) out.push_back(m.Value(i, j));
    }
    std::free(*nums);
    *nums = (double*)std::malloc(sizeof(double) * (out.size() > 0 ? out.size() : 1));
    for (size_t k = 0; k < out.size(); ++k) (*nums)[k] = out[k];
    *nnums = out.size();
    return solids;
}
static inline double vy_occt_volume(const TopoDS_Shape& s, gp_Pnt* centre) {
    GProp_GProps props;
    BRepGProp::VolumeProperties(s, props);
    if (centre != nullptr) *centre = props.CentreOfMass();
    return props.Mass();
}
static inline int64_t vy_occt_hollow(double volume, double cx, double cy, double cz, double th, int64_t axis, int64_t sign,
                                     int64_t** tags, size_t* ntags) {
    *ntags = 0;
    *tags = (int64_t*)std::malloc(sizeof(int64_t));
    int ierr = 0;
    std::string path = vy_occt_scratch("hollow");
    gmshWrite(path.c_str(), &ierr);
    TopoDS_Shape model;
    BRep_Builder builder;
    bool read = ierr == 0 && BRepTools::Read(model, path.c_str(), builder);
    std::remove(path.c_str());
    if (!read) return -1;
    TopoDS_Shape solid;
    for (TopExp_Explorer ex(model, TopAbs_SOLID); ex.More() && solid.IsNull(); ex.Next()) {
        gp_Pnt c;
        double v = vy_occt_volume(ex.Current(), &c);
        double scale = std::max(1.0, std::fabs(volume));
        if (std::fabs(v - volume) <= 1e-6 * scale && c.Distance(gp_Pnt(cx, cy, cz)) <= 1e-6 * std::max(1.0, std::cbrt(scale))) solid = ex.Current();
    }
    if (solid.IsNull()) return -1;
    TopoDS_Shape out;
    double taken = 0;
    try {
        BRepOffsetAPI_MakeOffsetShape* mk = new BRepOffsetAPI_MakeOffsetShape();
        mk->PerformBySimple(solid, -th);
        if (!mk->IsDone()) return -1;
        TopoDS_Shape shell = mk->Shape();
        TopExp_Explorer sx(shell, TopAbs_SHELL);
        TopoDS_Shape inner = shell;
        if (sx.More()) {
            ShapeFix_Solid* fix = new ShapeFix_Solid();
            inner = fix->SolidFromShell(TopoDS::Shell(sx.Current()));
        }
        if (vy_occt_volume(inner, nullptr) < 0) inner.Reverse();
        taken = vy_occt_volume(inner, nullptr);
        if (axis >= 0) {
            Bnd_Box box;
            BRepBndLib::Add(solid, box, Standard_True);
            double x0, y0, z0, x1, y1, z1;
            box.Get(x0, y0, z0, x1, y1, z1);
            double span = (axis == 0 ? x1 - x0 : axis == 1 ? y1 - y0 : z1 - z0) + 2 * th;
            gp_Vec d(axis == 0 ? sign * span : 0.0, axis == 1 ? sign * span : 0.0, axis == 2 ? sign * span : 0.0);
            gp_Trsf move;
            move.SetTranslation(d);
            BRepBuilderAPI_Transform* moved = new BRepBuilderAPI_Transform(inner, move, Standard_False);
            BRepAlgoAPI_Fuse* fuse = new BRepAlgoAPI_Fuse(inner, moved->Shape());
            inner = fuse->Shape();
        }
        BRepAlgoAPI_Cut* cut = new BRepAlgoAPI_Cut(solid, inner);
        out = cut->Shape();
    } catch (...) {
        return -1;
    }
    if (out.IsNull()) return -1;
    BRepCheck_Analyzer* check = new BRepCheck_Analyzer(out);
    // the cut must take the inner offset out: one solid, no more than the part less it (Open CASCADE's cut can come
    // back valid but in pieces that keep most of the part, as on a loft with a filleted top)
    int pieces = 0;
    for (TopExp_Explorer ex(out, TopAbs_SOLID); ex.More(); ex.Next()) ++pieces;
    double whole = vy_occt_volume(solid, nullptr), left = vy_occt_volume(out, nullptr);
    if (!check->IsValid() || pieces != 1 || left <= 0 || left > whole - taken + 1e-6 * whole) return -1;
    int* dim_tags = nullptr;
    size_t n = 0;
    vy_occt_import(out, &dim_tags, &n, &ierr);
    std::vector<int64_t> solids;
    for (size_t k = 0; k + 1 < n; k += 2)
        if (dim_tags[k] == 3) solids.push_back(dim_tags[k + 1]);
    if (dim_tags != nullptr) gmshFree(dim_tags);
    if (ierr != 0 || solids.empty()) return -1;
    std::free(*tags);
    *tags = (int64_t*)std::malloc(solids.size() * sizeof(int64_t));
    for (size_t k = 0; k < solids.size(); ++k) (*tags)[k] = solids[k];
    *ntags = solids.size();
    return (int64_t)solids.size();
}
// A point at a fraction of an edge's length (CadQuery's positionAt, by length).
static inline gp_Pnt vy_occt_at(BRepAdaptor_Curve* c, double length, double d) {
    return c->Value((new GCPnts_AbscissaPoint(*c, length * d, c->FirstParameter()))->Parameter());
}
static inline int64_t vy_occt_bores(double x, double y, double z, double** nums, size_t* nnums) {
    std::vector<double> out;
    *nnums = 0;
    *nums = (double*)std::malloc(sizeof(double));
    int ierr = 0;
    std::string path = vy_occt_scratch("bores");
    gmshWrite(path.c_str(), &ierr);
    TopoDS_Shape model;
    BRep_Builder builder;
    bool read = ierr == 0 && BRepTools::Read(model, path.c_str(), builder);
    std::remove(path.c_str());
    if (!read) return -1;
    TopExp_Explorer sx(model, TopAbs_SOLID);
    if (!sx.More()) return -1;
    TopoDS_Shape solid = sx.Current();
    TopoDS_Shape point = (new BRepBuilderAPI_MakeVertex(gp_Pnt(x, y, z)))->Shape();
    BRepClass3d_SolidClassifier* inside = new BRepClass3d_SolidClassifier(solid);
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(solid, TopAbs_FACE, faces);
    int64_t count = 0;
    for (int k = 1; k <= faces.Extent(); ++k) {
        const TopoDS_Face& f = TopoDS::Face(faces(k));
        BRepAdaptor_Surface* s = new BRepAdaptor_Surface(f);
        if (s->GetType() != GeomAbs_Cylinder) continue;
        gp_Cylinder cyl = s->Cylinder();
        gp_Pnt o = cyl.Location();
        gp_Dir u = cyl.Axis().Direction();
        GProp_GProps props;
        BRepGProp::SurfaceProperties(f, props);
        gp_Pnt c = props.CentreOfMass();
        double t = (c.X() - o.X()) * u.X() + (c.Y() - o.Y()) * u.Y() + (c.Z() - o.Z()) * u.Z();
        gp_Pnt foot(o.X() + t * u.X(), o.Y() + t * u.Y(), o.Z() + t * u.Z());
        inside->Perform(foot, 1e-6);
        if (inside->State() == TopAbs_IN || inside->IsOnAFace()) continue;  // material on its axis: a boss, not a hole
        BRepExtrema_DistShapeShape* d = new BRepExtrema_DistShapeShape();
        d->LoadS1(f);
        d->LoadS2(point);
        d->Perform();
        double away = d->IsDone() ? d->Value() : 1e300;
        double row[8] = {o.X(), o.Y(), o.Z(), u.X(), u.Y(), u.Z(), cyl.Radius(), away};
        for (double v : row) out.push_back(v);
        ++count;
    }
    std::free(*nums);
    *nums = (double*)std::malloc((out.empty() ? 1 : out.size()) * sizeof(double));
    for (size_t k = 0; k < out.size(); ++k) (*nums)[k] = out[k];
    *nnums = out.size();
    return count;
}
static inline int64_t vy_occt_outline(double offset, double** nums, size_t* nnums, int64_t** counts, size_t* ncounts) {
    std::vector<double> out;
    std::vector<int64_t> sizes;
    int64_t edges = -1;
    int ierr = 0;
    std::string path = vy_occt_scratch("outline");
    gmshWrite(path.c_str(), &ierr);
    TopoDS_Shape shape;
    BRep_Builder builder;
    bool read = ierr == 0 && BRepTools::Read(shape, path.c_str(), builder);
    std::remove(path.c_str());
    if (read) {
        TopExp_Explorer sx(shape, TopAbs_SOLID);
        TopoDS_Shape solid = sx.More() ? sx.Current() : shape;
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(solid, TopAbs_FACE, faces);
        int lowest = 0;
        double low = 0;
        for (int k = 1; k <= faces.Extent(); ++k) {
            GProp_GProps props;
            BRepGProp::SurfaceProperties(faces(k), props);
            double z = props.CentreOfMass().Z();
            if (lowest == 0 || z < low) {
                lowest = k;
                low = z;
            }
        }
        TopoDS_Wire wire;
        int pieces = 1;
        if (lowest > 0) {
            // a positive offset grows the outline, as CadQuery's does: Gmsh may keep the bottom face's wire turned the
            // other way, which turns Open CASCADE's offset inward, so the side is checked by the outline's box
            TopoDS_Wire base = BRepTools::OuterWire(TopoDS::Face(faces(lowest)));
            Bnd_Box b0;
            BRepBndLib::Add(base, b0);
            double size0 = b0.IsVoid() ? 0.0 : std::sqrt(b0.SquareExtent());
            for (int pass = 0; pass < 2 && wire.IsNull(); ++pass) {
                try {
                    BRepOffsetAPI_MakeOffset* mo = new BRepOffsetAPI_MakeOffset();
                    mo->Init(GeomAbs_Arc);
                    mo->AddWire(base);
                    mo->Perform(pass == 0 ? offset : -offset);
                    if (mo->IsDone()) {
                        // the widest of the wires it gives: a notch the tool cannot enter leaves its own loop too
                        TopoDS_Shape s = mo->Shape(), best;
                        double size1 = 0.0;
                        int count = 0;
                        if (!s.IsNull()) {
                            for (TopExp_Explorer wx(s, TopAbs_WIRE); wx.More(); wx.Next()) {
                                Bnd_Box b1;
                                BRepBndLib::Add(wx.Current(), b1);
                                double size = b1.IsVoid() ? 0.0 : std::sqrt(b1.SquareExtent());
                                ++count;
                                if (best.IsNull() || size > size1) {
                                    best = wx.Current();
                                    size1 = size;
                                }
                            }
                        }
                        if (!best.IsNull() && (offset == 0 || (size1 > size0) == (offset > 0) || (pass == 1 && offset > 0))) {
                            if (offset < 0 && count > 1) pieces = count;
                            wire = TopoDS::Wire(best);
                        }
                    }
                } catch (...) {
                }
            }
        }
        if (offset < 0 && lowest > 0 && (wire.IsNull() || pieces > 1)) {
            edges = wire.IsNull() ? -3 : -2;
        } else if (!wire.IsNull()) {
            TopTools_IndexedMapOfShape es;
            TopExp::MapShapes(wire, TopAbs_EDGE, es);
            edges = es.Extent();
            for (int k = 1; k <= es.Extent(); ++k) {
                size_t before = out.size();
                BRepAdaptor_Curve* c = new BRepAdaptor_Curve(TopoDS::Edge(es(k)));
                double length = GCPnts_AbscissaPoint::Length(*c);
                int kind = c->GetType() == GeomAbs_Line ? 1 : c->GetType() == GeomAbs_Circle ? 2 : 3;
                out.push_back(kind);
                gp_Pnt a = vy_occt_at(c, length, 0.0), b = vy_occt_at(c, length, 1.0);
                out.insert(out.end(), {a.X(), a.Y(), b.X(), b.Y()});
                if (kind == 2) {
                    gp_Pnt centre = c->Circle().Location();
                    gp_Pnt m = vy_occt_at(c, length, 0.5);
                    out.insert(out.end(), {centre.X(), centre.Y(), m.X(), m.Y()});
                } else if (kind == 3) {
                    int n = std::max(4, (int)std::ceil(length / 1.0));
                    for (int i = 0; i <= n; ++i) {
                        gp_Pnt p = vy_occt_at(c, length, (double)i / n);
                        out.push_back(p.X());
                        out.push_back(p.Y());
                    }
                }
                sizes.push_back((int64_t)(out.size() - before));
            }
        }
    }
    *nnums = out.size();
    *nums = (double*)std::malloc((out.size() ? out.size() : 1) * sizeof(double));
    for (size_t k = 0; k < out.size(); ++k) (*nums)[k] = out[k];
    *ncounts = sizes.size();
    *counts = (int64_t*)std::malloc((sizes.size() ? sizes.size() : 1) * sizeof(int64_t));
    for (size_t k = 0; k < sizes.size(); ++k) (*counts)[k] = sizes[k];
    return edges;
}
// One wire's points: its edges in the order they join, each from its start to its end as the wire runs it.
static inline void vy_occt_walk(const TopoDS_Wire& wire, std::vector<double>& pts) {
    std::vector<TopoDS_Edge> edges;
    for (TopoDS_Iterator it(wire); it.More(); it.Next())
        if (it.Value().ShapeType() == TopAbs_EDGE) edges.push_back(TopoDS::Edge(it.Value()));
    std::vector<bool> used(edges.size(), false);
    size_t at = 0;
    bool first = true;
    for (size_t step = 0; step < edges.size(); ++step) {
        const TopoDS_Edge& e = edges[at];
        used[at] = true;
        // made with new and never freed: Gmsh's library exports these classes' constructors but not their
        // virtual tables, which a destructor written here would need (the worker is a short-lived process)
        BRepAdaptor_Curve* c = new BRepAdaptor_Curve(e);
        double length = GCPnts_AbscissaPoint::Length(*c);
        int n = c->GetType() == GeomAbs_Line ? 1 : std::max(8, (int)std::ceil(length / 0.5));
        std::vector<gp_Pnt> ps;
        for (int k = 0; k <= n; ++k) {
            double d = (double)k / n;
            ps.push_back(c->Value((new GCPnts_AbscissaPoint(*c, length * d, c->FirstParameter()))->Parameter()));
        }
        if (e.Orientation() == TopAbs_REVERSED) std::reverse(ps.begin(), ps.end());
        for (size_t k = first ? 0 : 1; k < ps.size(); ++k) {
            pts.push_back(ps[k].X());
            pts.push_back(ps[k].Y());
        }
        first = false;
        TopoDS_Vertex last = TopExp::LastVertex(e, Standard_True);
        size_t next = edges.size();
        for (size_t j = 0; j < edges.size() && next == edges.size(); ++j)
            if (!used[j] && TopExp::FirstVertex(edges[j], Standard_True).IsSame(last)) next = j;
        for (size_t j = 0; j < edges.size() && next == edges.size(); ++j)
            if (!used[j]) next = j;
        if (next == edges.size()) break;
        at = next;
    }
}

static inline int64_t vy_occt_laser(const char* path, double kerf, double** xy, size_t* nxy, int64_t** counts, size_t* ncounts) {
    std::vector<double> pts;
    std::vector<int64_t> sizes;
    TopoDS_Shape shape;
    BRep_Builder builder;
    bool read = BRepTools::Read(shape, path, builder);
    if (read) {
        TopExp_Explorer sx(shape, TopAbs_SOLID);
        TopoDS_Shape solid = sx.More() ? sx.Current() : shape;
        Bnd_Box box;
        BRepBndLib::AddOptimal(solid, box, Standard_False, Standard_False);
        double x0, y0, z0, x1, y1, z1;
        box.Get(x0, y0, z0, x1, y1, z1);
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(solid, TopAbs_FACE, faces);
        for (int k = 1; k <= faces.Extent(); ++k) {
            const TopoDS_Face& f = TopoDS::Face(faces(k));
            double u0, u1, v0, v1;
            BRepTools::UVBounds(f, u0, u1, v0, v1);
            // the normal at the middle of the face's parameters, turned with the face (BRepGProp_Face::Normal)
            Handle(Geom_Surface) surface = BRep_Tool::Surface(f);
            if (surface.IsNull()) continue;
            gp_Pnt p;
            gp_Vec du, dv;
            surface->D1(0.5 * (u0 + u1), 0.5 * (v0 + v1), p, du, dv);
            gp_Vec nv = du.Crossed(dv);
            if (f.Orientation() == TopAbs_REVERSED) nv.Reverse();
            if (nv.Magnitude() > 0) nv.Normalize();
            if (std::fabs(nv.Z()) < 1e-6) continue;
            GProp_GProps props;
            BRepGProp::SurfaceProperties(f, props);
            double cz = props.CentreOfMass().Z();
            bool plane = surface->IsKind(STANDARD_TYPE(Geom_Plane));
            if (!(plane && std::fabs(std::fabs(nv.Z()) - 1) < 1e-6 && (std::fabs(cz - z1) < 1e-6 || std::fabs(cz - z0) < 1e-6)) || nv.Z() <= 0) continue;
            TopoDS_Wire outer = BRepTools::OuterWire(f);
            std::vector<std::pair<TopoDS_Wire, double>> wires = {{outer, kerf / 2}};
            TopTools_IndexedMapOfShape ws;
            TopExp::MapShapes(f, TopAbs_WIRE, ws);
            for (int i = 1; i <= ws.Extent(); ++i)
                if (!ws(i).IsSame(outer)) wires.push_back({TopoDS::Wire(ws(i)), -kerf / 2});
            for (auto& w : wires) {
                TopoDS_Wire cut = w.first;
                // sharp corners, or arc joins where they do not close the outline up (a spline), as std_laser._offset
                for (int join = 0; join < 2 && w.second != 0; ++join) {
                    BRepOffsetAPI_MakeOffset* mo = new BRepOffsetAPI_MakeOffset();
                    mo->Init(join == 0 ? GeomAbs_Intersection : GeomAbs_Arc);
                    mo->AddWire(w.first);
                    mo->Perform(w.second);
                    if (!mo->IsDone()) return -1;
                    TopoDS_Shape s = mo->Shape();
                    int pieces = 0;
                    if (s.ShapeType() == TopAbs_COMPOUND) {
                        TopoDS_Shape one;
                        for (TopoDS_Iterator it(s); it.More(); it.Next(), ++pieces) one = it.Value();
                        if (pieces == 0) return -1;
                        TopoDS_Iterator it(s);
                        s = it.Value();
                    } else {
                        pieces = 1;
                    }
                    if (s.ShapeType() != TopAbs_WIRE) return -1;
                    cut = TopoDS::Wire(s);
                    if (pieces == 1 && BRep_Tool::IsClosed(cut)) break;
                }
                size_t before = pts.size();
                vy_occt_walk(cut, pts);
                sizes.push_back((int64_t)((pts.size() - before) / 2));
            }
        }
    }
    *nxy = pts.size();
    *xy = (double*)std::malloc((pts.size() ? pts.size() : 1) * sizeof(double));
    for (size_t i = 0; i < pts.size(); ++i) (*xy)[i] = pts[i];
    *ncounts = sizes.size();
    *counts = (int64_t*)std::malloc((sizes.size() ? sizes.size() : 1) * sizeof(int64_t));
    for (size_t i = 0; i < sizes.size(); ++i) (*counts)[i] = sizes[i];
    return read ? (int64_t)sizes.size() : -1;
}
// One edge of the view, sampled as blueprint._polylines samples it once BRepLib::BuildCurves3d has lifted it to the
// plane of the drawing: the curve is the edge's own on that plane, so its points are the same.
static inline void vy_occt_hlr_edge(const TopoDS_Edge& e, bool hidden, std::vector<double>& pts, std::vector<int64_t>& counts) {
    if (e.IsNull()) return;
    Handle(Geom2d_Curve) c2;
    Handle(Geom_Surface) surface;
    TopLoc_Location loc;
    double f, l;
    BRep_Tool::CurveOnSurface(e, c2, surface, loc, f, l);
    if (c2.IsNull()) return;
    Geom2dAdaptor_Curve* c = new Geom2dAdaptor_Curve(c2, f, l);
    GCPnts_QuasiUniformDeflection* q = new GCPnts_QuasiUniformDeflection(*c, 0.01, f, l);
    if (!q->IsDone() || q->NbPoints() < 2) return;
    for (int i = 1; i <= q->NbPoints(); ++i) {
        gp_Pnt p = q->Value(i);
        pts.push_back(p.X());
        pts.push_back(p.Y());
    }
    counts.push_back(hidden ? -(int64_t)q->NbPoints() : (int64_t)q->NbPoints());
}

// HLRBRep_HLRToShape::DrawEdge: an edge's visible (or hidden) parts.
static inline void vy_occt_hlr_draw_edge(bool visible, bool in_face, int typ, HLRBRep_EdgeData& ed, std::vector<double>& pts, std::vector<int64_t>& counts) {
    bool todraw = in_face ? true : typ == 3 ? (ed.Rg1Line() && !ed.RgNLine()) : typ == 4 ? ed.RgNLine() : !ed.Rg1Line();
    if (!todraw) return;
    double sta, end;
    Standard_ShortReal tolsta, tolend;
    HLRAlgo_EdgeIterator it;
    if (visible) {
        for (it.InitVisible(ed.Status()); it.MoreVisible(); it.NextVisible()) {
            it.Visible(sta, tolsta, end, tolend);
            vy_occt_hlr_edge(HLRBRep::MakeEdge(ed.Geometry(), sta, end), false, pts, counts);
        }
    } else {
        for (it.InitHidden(ed.Status()); it.MoreHidden(); it.NextHidden()) {
            it.Hidden(sta, tolsta, end, tolend);
            vy_occt_hlr_edge(HLRBRep::MakeEdge(ed.Geometry(), sta, end), true, pts, counts);
        }
    }
}

// HLRBRep_HLRToShape::DrawFace: the edges of one face of the kind asked for.
static inline void vy_occt_hlr_draw_face(bool visible, int typ, int iface, Handle(HLRBRep_Data)& ds, std::vector<double>& pts, std::vector<int64_t>& counts) {
    HLRBRep_FaceIterator itf;
    for (itf.InitEdge(ds->FDataArray().ChangeValue(iface)); itf.MoreEdge(); itf.NextEdge()) {
        int ie = itf.Edge();
        HLRBRep_EdgeData& edf = ds->EDataArray().ChangeValue(ie);
        if (edf.Used()) continue;
        bool todraw;
        if (typ == 1) todraw = itf.IsoLine();
        else if (typ == 2) todraw = itf.Internal();
        else if (typ == 3) todraw = edf.Rg1Line() && !edf.RgNLine() && !itf.OutLine();
        else if (typ == 4) todraw = edf.RgNLine() && !itf.OutLine();
        else todraw = !(itf.IsoLine() || itf.Internal() || (edf.Rg1Line() && !itf.OutLine()));
        if (todraw) {
            vy_occt_hlr_draw_edge(visible, true, typ, edf, pts, counts);
            edf.Used(Standard_True);
        } else if ((typ > 4 || typ == 2) && (edf.Rg1Line() && !itf.OutLine())) {
            int hc = edf.HideCount();
            if (hc > 0) edf.Used(Standard_True);
            else edf.HideCount(hc + 1);
        } else {
            edf.Used(Standard_True);
        }
    }
}

// HLRBRep_HLRToShape::InternalCompound for the whole shape, in 2-D: VCompound is (5, visible), Rg1LineVCompound
// (3, visible), OutLineVCompound (2, visible), HCompound (5, hidden), OutLineHCompound (2, hidden).
static inline void vy_occt_hlr_compound(int typ, bool visible, Handle(HLRBRep_Data)& ds, std::vector<double>& pts, std::vector<int64_t>& counts) {
    ds->Projector().Scaled(Standard_True);
    int e2 = ds->NbEdges(), f2 = ds->NbFaces();
    for (int ie = 1; ie <= e2; ++ie) {
        HLRBRep_EdgeData& ed = ds->EDataArray().ChangeValue(ie);
        if (ed.Selected() && !ed.Vertical()) {
            ed.Used(Standard_False);
            ed.HideCount(0);
        } else ed.Used(Standard_True);
    }
    for (int iface = 1; iface <= f2; ++iface) vy_occt_hlr_draw_face(visible, typ, iface, ds, pts, counts);
    if (typ >= 3) {
        for (int ie = 1; ie <= e2; ++ie) {
            HLRBRep_EdgeData& ed = ds->EDataArray().ChangeValue(ie);
            if (!ed.Used()) {
                vy_occt_hlr_draw_edge(visible, false, typ, ed, pts, counts);
                ed.Used(Standard_True);
            }
        }
    }
    ds->Projector().Scaled(Standard_False);
}

static inline int64_t vy_occt_hlr(const char* path, double dx, double dy, double dz, double xx, double xy_, double xz, int64_t hidden,
                                  double** xy, size_t* nxy, int64_t** counts, size_t* ncounts) {
    std::vector<double> pts;
    std::vector<int64_t> sizes;
    TopoDS_Shape shape;
    BRep_Builder builder;
    std::vector<TopoDS_Shape> shapes;
    bool read = true;
    if (path[0] == '@') {
        // several parts, each moved (an assembly drawing): a line "DX DY DZ PATH" for each, every solid added
        std::ifstream in(path + 1);
        read = in.good();
        std::string line;
        while (read && std::getline(in, line)) {
            std::istringstream words(line);
            double mx, my, mz;
            if (!(words >> mx >> my >> mz)) continue;
            std::string file;
            std::getline(words >> std::ws, file);
            if (!file.empty() && file.back() == '\r') file.pop_back();
            TopoDS_Shape one;
            if (!BRepTools::Read(one, file.c_str(), builder)) { read = false; break; }
            gp_Trsf t;
            t.SetTranslation(gp_Vec(mx, my, mz));
            for (TopExp_Explorer sx(one, TopAbs_SOLID); sx.More(); sx.Next())
                shapes.push_back((mx != 0 || my != 0 || mz != 0) ? sx.Current().Moved(TopLoc_Location(t)) : sx.Current());
        }
    } else {
        read = BRepTools::Read(shape, path, builder);
        shapes.push_back(shape);
    }
    if (read) {
        Handle(HLRBRep_Algo) hlr = new HLRBRep_Algo();
        for (auto& one : shapes) hlr->Add(one);
        hlr->Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(dx, dy, dz), gp_Dir(xx, xy_, xz))));
        hlr->Update();
        hlr->Hide();
        Handle(HLRBRep_Data) ds = hlr->DataStructure();
        if (!ds.IsNull()) {
            vy_occt_hlr_compound(5, true, ds, pts, sizes);
            vy_occt_hlr_compound(3, true, ds, pts, sizes);
            vy_occt_hlr_compound(2, true, ds, pts, sizes);
            if (hidden) {
                vy_occt_hlr_compound(5, false, ds, pts, sizes);
                vy_occt_hlr_compound(2, false, ds, pts, sizes);
            }
        }
    }
    *nxy = pts.size();
    *xy = (double*)std::malloc((pts.size() ? pts.size() : 1) * sizeof(double));
    for (size_t i = 0; i < pts.size(); ++i) (*xy)[i] = pts[i];
    *ncounts = sizes.size();
    *counts = (int64_t*)std::malloc((sizes.size() ? sizes.size() : 1) * sizeof(int64_t));
    for (size_t i = 0; i < sizes.size(); ++i) (*counts)[i] = sizes[i];
    return read ? (int64_t)sizes.size() : -1;
}
static inline void vy_occt_out(const std::vector<double>& nums, const std::vector<int64_t>& sizes, double** xy, size_t* nxy, int64_t** counts, size_t* ncounts) {
    *nxy = nums.size();
    *xy = (double*)std::malloc((nums.size() ? nums.size() : 1) * sizeof(double));
    for (size_t i = 0; i < nums.size(); ++i) (*xy)[i] = nums[i];
    *ncounts = sizes.size();
    *counts = (int64_t*)std::malloc((sizes.size() ? sizes.size() : 1) * sizeof(int64_t));
    for (size_t i = 0; i < sizes.size(); ++i) (*counts)[i] = sizes[i];
}

static inline TopoDS_Shape vy_occt_solid_of(const TopoDS_Shape& shape) {
    TopExp_Explorer sx(shape, TopAbs_SOLID);
    return sx.More() ? sx.Current() : shape;
}

static inline int64_t vy_occt_faces(const char* path, double** xy, size_t* nxy, int64_t** counts, size_t* ncounts) {
    std::vector<double> nums;
    std::vector<int64_t> sizes;
    TopoDS_Shape shape;
    BRep_Builder builder;
    bool read = BRepTools::Read(shape, path, builder);
    if (read) {
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(shape, TopAbs_FACE, faces);
        for (int k = 1; k <= faces.Extent(); ++k) {
            const TopoDS_Face& f = TopoDS::Face(faces(k));
            BRepAdaptor_Surface* a = new BRepAdaptor_Surface(f, Standard_True);
            size_t before = nums.size();
            double u0, u1, v0, v1;
            BRepTools::UVBounds(f, u0, u1, v0, v1);
            GeomAbs_SurfaceType t = a->GetType();
            if (t == GeomAbs_Cylinder) {
                gp_Cylinder c = a->Cylinder();
                gp_Pnt m = a->Value(0.5 * (u0 + u1), 0.5 * (v0 + v1));
                double v[] = {1, c.Axis().Direction().X(), c.Axis().Direction().Y(), c.Axis().Direction().Z(),
                              c.Axis().Location().X(), c.Axis().Location().Y(), c.Axis().Location().Z(), c.Radius(),
                              u0, u1, v0, v1, m.X(), m.Y(), m.Z()};
                nums.insert(nums.end(), v, v + 15);
            } else if (t == GeomAbs_Cone) {
                gp_Cone c = a->Cone();
                gp_Pnt p0 = a->Value(0.5 * (u0 + u1), v0), p1 = a->Value(0.5 * (u0 + u1), v1);
                double v[] = {2, c.Axis().Direction().X(), c.Axis().Direction().Y(), c.Axis().Direction().Z(),
                              c.Axis().Location().X(), c.Axis().Location().Y(), c.Axis().Location().Z(), c.SemiAngle(),
                              u0, u1, v0, v1, p0.X(), p0.Y(), p0.Z(), p1.X(), p1.Y(), p1.Z()};
                nums.insert(nums.end(), v, v + 18);
            } else if (t == GeomAbs_Torus) {
                nums.push_back(3);
                nums.push_back(a->Torus().MinorRadius());
            } else {
                nums.push_back(0);
            }
            sizes.push_back((int64_t)(nums.size() - before));
        }
        // last, the solid's exact box (std_cad.exact_bbox: BRepBndLib::AddOptimal, no triangulation, no tolerance)
        Bnd_Box box;
        BRepBndLib::AddOptimal(vy_occt_solid_of(shape), box, Standard_False, Standard_False);
        double b[7] = {9, 0, 0, 0, 0, 0, 0};
        box.Get(b[1], b[2], b[3], b[4], b[5], b[6]);
        nums.insert(nums.end(), b, b + 7);
        sizes.push_back(7);
    }
    vy_occt_out(nums, sizes, xy, nxy, counts, ncounts);
    return read ? (int64_t)sizes.size() : -1;
}

static inline int64_t vy_occt_probe(const char* path, const char* questions, double** xy, size_t* nxy, int64_t** counts, size_t* ncounts) {
    std::vector<double> nums;
    std::vector<int64_t> sizes;
    TopoDS_Shape shape;
    BRep_Builder builder;
    bool read = BRepTools::Read(shape, path, builder);
    std::ifstream in(questions);
    bool ok = read && in.good();
    if (ok) {
        TopoDS_Shape solid = vy_occt_solid_of(shape);
        BRepClass3d_SolidClassifier* classifier = new BRepClass3d_SolidClassifier(solid);
        std::vector<IntCurvesFace_Intersector*> faces;
        TopTools_IndexedMapOfShape fs;
        TopExp::MapShapes(solid, TopAbs_FACE, fs);
        for (int k = 1; k <= fs.Extent(); ++k) faces.push_back(new IntCurvesFace_Intersector(TopoDS::Face(fs(k)), 1e-6, Standard_True, Standard_True));
        std::string line;
        while (std::getline(in, line)) {
            std::istringstream w(line);
            std::string kind;
            if (!(w >> kind)) continue;
            size_t before = nums.size();
            if (kind == "in") {
                double x = 0, y = 0, z = 0, tol = 0;
                w >> x >> y >> z >> tol;
                classifier->Perform(gp_Pnt(x, y, z), tol);
                nums.push_back(classifier->State() == TopAbs_IN ? 1 : 0);
            } else {
                double x = 0, y = 0, z = 0, dx = 0, dy = 0, dz = 1, length = 0;
                w >> x >> y >> z >> dx >> dy >> dz >> length;
                gp_Lin l(gp_Pnt(x, y, z), gp_Dir(dx, dy, dz));
                std::vector<double> hits;
                for (IntCurvesFace_Intersector* f : faces) {
                    f->Perform(l, 0.0, length);
                    if (!f->IsDone()) continue;
                    for (int i = 1; i <= f->NbPnt(); ++i) hits.push_back(f->WParameter(i));
                }
                std::sort(hits.begin(), hits.end());
                nums.insert(nums.end(), hits.begin(), hits.end());
            }
            sizes.push_back((int64_t)(nums.size() - before));
        }
    }
    vy_occt_out(nums, sizes, xy, nxy, counts, ncounts);
    return ok ? (int64_t)sizes.size() : -1;
}

// One wire as a ring of points (blueprint._wire_points): its edges in the order they join, each sampled to 0.01 mm
// from its start to its end as the wire runs it, the last point of each left to the next edge.
static inline void vy_occt_ring(const TopoDS_Wire& wire, std::vector<double>& pts, double tol = 0.01) {
    std::vector<TopoDS_Edge> edges;
    for (TopoDS_Iterator it(wire); it.More(); it.Next())
        if (it.Value().ShapeType() == TopAbs_EDGE) edges.push_back(TopoDS::Edge(it.Value()));
    std::vector<bool> used(edges.size(), false);
    size_t at = 0;
    for (size_t step = 0; step < edges.size(); ++step) {
        const TopoDS_Edge& e = edges[at];
        used[at] = true;
        BRepAdaptor_Curve* c = new BRepAdaptor_Curve(e);
        GCPnts_QuasiUniformDeflection* q = new GCPnts_QuasiUniformDeflection(*c, tol, c->FirstParameter(), c->LastParameter());
        std::vector<gp_Pnt> ps;
        if (q->IsDone())
            for (int i = 1; i <= q->NbPoints(); ++i) ps.push_back(q->Value(i));
        if (e.Orientation() == TopAbs_REVERSED) std::reverse(ps.begin(), ps.end());
        for (size_t k = 0; k + 1 < ps.size(); ++k) {
            pts.push_back(ps[k].X());
            pts.push_back(ps[k].Z());
        }
        TopoDS_Vertex last = TopExp::LastVertex(e, Standard_True);
        size_t next = edges.size();
        for (size_t j = 0; j < edges.size() && next == edges.size(); ++j)
            if (!used[j] && TopExp::FirstVertex(edges[j], Standard_True).IsSame(last)) next = j;
        for (size_t j = 0; j < edges.size() && next == edges.size(); ++j)
            if (!used[j]) next = j;
        if (next == edges.size()) break;
        at = next;
    }
}

static inline int64_t vy_occt_section_at(const char* path, double at_y, const char* out, double tol, double** xy, size_t* nxy, int64_t** counts, size_t* ncounts) {
    std::vector<double> nums;
    std::vector<int64_t> sizes;
    TopoDS_Shape shape;
    BRep_Builder builder;
    bool ok = BRepTools::Read(shape, path, builder);
    if (ok) {
        TopoDS_Shape solid = vy_occt_solid_of(shape);
        Bnd_Box box;
        BRepBndLib::Add(solid, box, Standard_True);
        double x0, y0, z0, x1, y1, z1;
        box.Get(x0, y0, z0, x1, y1, z1);
        double big = std::max(x1 - x0, std::max(y1 - y0, z1 - z0)) * 4 + 10;
        BRepPrimAPI_MakeBox* mb = new BRepPrimAPI_MakeBox(gp_Pnt(0.5 * (x0 + x1) - big / 2, y0 - big, 0.5 * (z0 + z1) - big / 2), big, at_y - (y0 - big), big);
        BRepAlgoAPI_Cut* cut = new BRepAlgoAPI_Cut(solid, mb->Shape(), Message_ProgressRange());
        ok = cut->IsDone();
        if (ok) {
            TopoDS_Shape kept = cut->Shape();
            ok = BRepTools::Write(kept, out);
            TopTools_IndexedMapOfShape faces;
            TopExp::MapShapes(kept, TopAbs_FACE, faces);
            for (int k = 1; ok && k <= faces.Extent(); ++k) {
                const TopoDS_Face& f = TopoDS::Face(faces(k));
                double u0, u1, v0, v1;
                BRepTools::UVBounds(f, u0, u1, v0, v1);
                Handle(Geom_Surface) surface = BRep_Tool::Surface(f);
                if (surface.IsNull()) continue;
                gp_Pnt p;
                gp_Vec du, dv;
                surface->D1(0.5 * (u0 + u1), 0.5 * (v0 + v1), p, du, dv);
                gp_Vec nv = du.Crossed(dv);
                if (f.Orientation() == TopAbs_REVERSED) nv.Reverse();
                if (nv.Magnitude() > 0) nv.Normalize();
                GProp_GProps props;
                BRepGProp::SurfaceProperties(f, props);
                double cy = props.CentreOfMass().Y();
                if (!(std::fabs(cy - at_y) < 1e-4 && std::fabs(std::fabs(nv.Y()) - 1) < 1e-6)) continue;
                TopoDS_Wire outer = BRepTools::OuterWire(f);
                std::vector<TopoDS_Wire> wires = {outer};
                TopTools_IndexedMapOfShape ws;
                TopExp::MapShapes(f, TopAbs_WIRE, ws);
                for (int i = 1; i <= ws.Extent(); ++i)
                    if (!ws(i).IsSame(outer)) wires.push_back(TopoDS::Wire(ws(i)));
                for (auto& w : wires) {
                    std::vector<double> ring;
                    vy_occt_ring(w, ring, tol);
                    if (ring.size() >= 6) {
                        nums.insert(nums.end(), ring.begin(), ring.end());
                        sizes.push_back((int64_t)ring.size());
                    }
                }
            }
        }
    }
    vy_occt_out(nums, sizes, xy, nxy, counts, ncounts);
    return ok ? (int64_t)sizes.size() : -1;
}

// The part cut at y, each curve within 0.01 mm of its chords (the blueprint's section).
static inline int64_t vy_occt_section(const char* path, double at_y, const char* out, double** xy, size_t* nxy, int64_t** counts, size_t* ncounts) {
    return vy_occt_section_at(path, at_y, out, 0.01, xy, nxy, counts, ncounts);
}

// ---------------------------------------------------------------------------------------------------- the viewer

// Python's sum() of floats (3.12 on): Neumaier's compensated sum, so the last digits agree with viewer.py's.
static inline double vy_occt_pysum3(double a, double b, double c) {
    double s = 0.0, comp = 0.0;
    for (double x : {a, b, c}) {
        double t = s + x;
        if (std::fabs(s) >= std::fabs(x)) comp += (s - t) + x; else comp += (x - t) + s;
        s = t;
    }
    if (comp != 0.0 && std::isfinite(comp)) s += comp;
    return s;
}

// CadQuery's Face.normalAt(point): the point projected on the face's surface, the face's normal there (turned
// with the face), made a unit vector; false where the kernel cannot give one.
static inline bool vy_occt_normal_at(const TopoDS_Face& face, const gp_Pnt& at, gp_Vec& out) {
    try {
        // a cone's apex: Open CASCADE raises there (in Gmsh's library, past any catch here), as CadQuery's does
        BRepAdaptor_Surface* sa = new BRepAdaptor_Surface(face, Standard_True);
        if (sa->GetType() == GeomAbs_Cone && sa->Cone().Apex().Distance(at) < 1e-7) return false;
        Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
        // made with new and never freed, as the laser's adaptors: Gmsh's library does not export their virtual
        // tables; and caught as anything, since it does not export its exceptions' type information either
        GeomAPI_ProjectPointOnSurf* projector = new GeomAPI_ProjectPointOnSurf(at, surface);
        if (!projector->IsDone() || projector->NbPoints() < 1) return false;  // where CadQuery's projection raises
        Standard_Real u, v;
        projector->LowerDistanceParameters(u, v);
        gp_Pnt p;
        gp_Vec vn;
        // BRepGProp_Face::Normal: the surface's derivatives crossed, turned with a reversed face
        gp_Vec du, dv;
        sa->D1(u, v, p, du, dv);
        vn = du.Crossed(dv);
        if (face.Orientation() == TopAbs_REVERSED) vn.Reverse();
        if (vn.Magnitude() <= gp::Resolution()) return false;  // a cone's apex: gp_Vec::Normalized raises there
        out = vn.Normalized();
        return true;
    } catch (...) {
        return false;
    }
}

// CadQuery's Edge.positionAt(d): the point a fraction d of the edge's length along it.
static inline gp_Pnt vy_occt_position_at(const TopoDS_Edge& e, double d) {
    BRepAdaptor_Curve* curve = new BRepAdaptor_Curve(e);
    double l = GCPnts_AbscissaPoint::Length(*curve);
    return curve->Value((new GCPnts_AbscissaPoint(*curve, l * d, curve->FirstParameter()))->Parameter());
}

static inline void vy_occt_base64(std::FILE* f, const std::vector<float>& xs) {
    static const char* abc = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::vector<unsigned char> b(xs.size() * 4);
    for (size_t i = 0; i < xs.size(); ++i) {
        uint32_t u;
        std::memcpy(&u, &xs[i], 4);
        b[4 * i] = (unsigned char)(u & 0xff); b[4 * i + 1] = (unsigned char)((u >> 8) & 0xff);
        b[4 * i + 2] = (unsigned char)((u >> 16) & 0xff); b[4 * i + 3] = (unsigned char)(u >> 24);
    }
    std::string out;
    out.reserve((b.size() + 2) / 3 * 4);
    size_t i = 0;
    for (; i + 2 < b.size(); i += 3) {
        uint32_t n = ((uint32_t)b[i] << 16) | ((uint32_t)b[i + 1] << 8) | b[i + 2];
        out += abc[(n >> 18) & 63]; out += abc[(n >> 12) & 63]; out += abc[(n >> 6) & 63]; out += abc[n & 63];
    }
    if (i + 1 == b.size()) {
        uint32_t n = (uint32_t)b[i] << 16;
        out += abc[(n >> 18) & 63]; out += abc[(n >> 12) & 63]; out += "==";
    } else if (i + 2 == b.size()) {
        uint32_t n = ((uint32_t)b[i] << 16) | ((uint32_t)b[i + 1] << 8);
        out += abc[(n >> 18) & 63]; out += abc[(n >> 12) & 63]; out += abc[(n >> 6) & 63]; out += '=';
    }
    std::fputs(out.c_str(), f);
    std::fputc('\n', f);
}

struct vy_occt_thread { double ax[3], c[3], pitch, r, lo, hi; };

// viewer._thread_at: the tapped hole a cylindrical face is the wall of, or -1.
static inline int vy_occt_thread_at(const TopoDS_Face& face, const std::vector<vy_occt_thread>& threads) {
    if (threads.empty()) return -1;
    BRepAdaptor_Surface* sa = new BRepAdaptor_Surface(face);
    if (sa->GetType() != GeomAbs_Cylinder) return -1;
    gp_Cylinder cyl = sa->Cylinder();
    gp_Dir d = cyl.Axis().Direction();
    gp_Pnt o = cyl.Axis().Location();
    for (size_t k = 0; k < threads.size(); ++k) {
        const vy_occt_thread& t = threads[k];
        if (std::fabs(std::fabs(d.X() * t.ax[0] + d.Y() * t.ax[1] + d.Z() * t.ax[2]) - 1) > 1e-6 || std::fabs(cyl.Radius() - t.r) > 1e-3) continue;
        double w[3] = {o.X() - t.c[0], o.Y() - t.c[1], o.Z() - t.c[2]};
        double along = vy_occt_pysum3(w[0] * t.ax[0], w[1] * t.ax[1], w[2] * t.ax[2]);
        if (vy_occt_pysum3(w[0] * w[0], w[1] * w[1], w[2] * w[2]) - along * along < 1e-6) return (int)k;
    }
    return -1;
}

//   vy_occt_view(path, threads, out, tolerance, angular, &box)   the part in the BREP file meshed for `daponte view` as
//       viewer._mesh meshes it: the whole solid meshed (`tolerance` mm absolute, `angular` rad: 0.02 mm and 0.1 rad
//       for a model, 0.2 mm and 0.3 rad for a part drawn plain around an FEA map) after its old triangulation is cleared, each
//       face's triangles unindexed with a plane's normal averaged and a curved face's the surface's own at each
//       vertex; the edges a CAD tool draws with tangent edges removed, a line by its ends and a curve at
//       max(12, min(96, length / 1.2 mm)) segments; and each tapped hole's wall its axis and the helix's phase,
//       the holes given by the file `threads` ("-" for none), one a line: AX AY AZ CX CY CZ PITCH RADIUS LO HI.
//       Written to `out` as four lines of base64 float32: positions, normals, edges and the thread (empty when no
//       vertex is on a thread); `box` is the exact box (BRepBndLib::AddOptimal) xmin ymin zmin xmax ymax zmax. Its
//       value is the number of triangles, or -1 when a file cannot be read or written
static inline int64_t vy_occt_view(const char* path, const char* threads_path, const char* out, double tolerance, double angular,
                                   double** box, size_t* nbox, int64_t** counts, size_t* ncounts) {
    std::vector<double> nums;
    std::vector<int64_t> sizes;
    TopoDS_Shape shape;
    BRep_Builder builder;
    std::vector<vy_occt_thread> threads;
    bool ok = BRepTools::Read(shape, path, builder);
    if (ok && std::string(threads_path) != "-") {
        std::ifstream in(threads_path);
        if (!in) ok = false;
        std::string line;
        while (ok && std::getline(in, line)) {
            std::istringstream ws(line);
            vy_occt_thread t;
            if (ws >> t.ax[0] >> t.ax[1] >> t.ax[2] >> t.c[0] >> t.c[1] >> t.c[2] >> t.pitch >> t.r >> t.lo >> t.hi) threads.push_back(t);
        }
    }
    std::FILE* f = ok ? std::fopen(out, "wb") : nullptr;
    if (!f) ok = false;
    int64_t triangles = 0;
    if (ok) {
        BRepTools::Clean(shape);
        Bnd_Box bb;
        BRepBndLib::AddOptimal(shape, bb);
        double x0, y0, z0, x1, y1, z1;
        bb.Get(x0, y0, z0, x1, y1, z1);
        nums = {x0, y0, z0, x1, y1, z1};
        BRepMesh_IncrementalMesh(shape, tolerance, Standard_False, angular, Standard_True);
        std::vector<float> pos, nor, thr;
        bool any_thread = false;
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(shape, TopAbs_FACE, faces);
        for (int fk = 1; fk <= faces.Extent(); ++fk) {
            const TopoDS_Face& face = TopoDS::Face(faces(fk));
            int ti = vy_occt_thread_at(face, threads);
            if (!BRepTools::Triangulation(face, tolerance)) BRepMesh_IncrementalMesh(face, tolerance, Standard_True, angular);
            TopLoc_Location loc;
            Handle(Poly_Triangulation) poly = BRep_Tool::Triangulation(face, loc);
            if (poly.IsNull()) continue;
            gp_Trsf trsf = loc.Transformation();
            bool reverse = face.Orientation() == TopAbs_REVERSED;
            std::vector<gp_Pnt> pts;
            for (int i = 1; i <= poly->NbNodes(); ++i) pts.push_back(poly->Node(i).Transformed(trsf));
            std::vector<std::array<int, 3>> tris;
            for (int i = 1; i <= poly->NbTriangles(); ++i) {
                const Poly_Triangle& t = poly->Triangle(i);
                int a = t.Value(1) - 1, b = t.Value(2) - 1, c = t.Value(3) - 1;
                tris.push_back(reverse ? std::array<int, 3>{a, c, b} : std::array<int, 3>{a, b, c});
            }
            std::vector<std::array<double, 3>> acc(pts.size(), std::array<double, 3>{0.0, 0.0, 0.0});
            for (const auto& tr : tris) {
                const gp_Pnt &pa = pts[tr[0]], &pb = pts[tr[1]], &pc = pts[tr[2]];
                double u[3] = {pb.X() - pa.X(), pb.Y() - pa.Y(), pb.Z() - pa.Z()};
                double w[3] = {pc.X() - pa.X(), pc.Y() - pa.Y(), pc.Z() - pa.Z()};
                double n[3] = {u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]};
                for (int i : tr)
                    for (int k = 0; k < 3; ++k) acc[i][k] += n[k];
            }
            if ((new BRepAdaptor_Surface(face))->GetType() != GeomAbs_Plane) {
                for (size_t i = 0; i < pts.size(); ++i) {
                    gp_Vec sn;
                    if (!vy_occt_normal_at(face, pts[i], sn)) continue;
                    const std::array<double, 3>& n = acc[i];
                    double flip = sn.X() * n[0] + sn.Y() * n[1] + sn.Z() * n[2] < 0 ? -1.0 : 1.0;
                    acc[i] = {flip * sn.X(), flip * sn.Y(), flip * sn.Z()};
                }
            }
            double e1[3] = {0, 0, 0}, e2[3] = {0, 0, 0};
            const vy_occt_thread* th = ti >= 0 ? &threads[ti] : nullptr;
            if (th) {
                const double* ax = th->ax;
                double u0[3] = {1.0, 0.0, 0.0};
                if (!(std::fabs(ax[0]) < 0.9)) { u0[0] = 0.0; u0[1] = 1.0; }
                e1[0] = ax[1] * u0[2] - ax[2] * u0[1]; e1[1] = ax[2] * u0[0] - ax[0] * u0[2]; e1[2] = ax[0] * u0[1] - ax[1] * u0[0];
                e2[0] = ax[1] * e1[2] - ax[2] * e1[1]; e2[1] = ax[2] * e1[0] - ax[0] * e1[2]; e2[2] = ax[0] * e1[1] - ax[1] * e1[0];
            }
            for (const auto& tr : tris) {
                double ph_along[3] = {0, 0, 0}, ph_ang[3] = {0, 0, 0};
                if (th) {
                    for (int j = 0; j < 3; ++j) {
                        const gp_Pnt& p = pts[tr[j]];
                        double w[3] = {p.X() - th->c[0], p.Y() - th->c[1], p.Z() - th->c[2]};
                        double along = vy_occt_pysum3(w[0] * th->ax[0], w[1] * th->ax[1], w[2] * th->ax[2]);
                        double ang = std::atan2(vy_occt_pysum3(w[0] * e2[0], w[1] * e2[1], w[2] * e2[2]),
                                                vy_occt_pysum3(w[0] * e1[0], w[1] * e1[1], w[2] * e1[2]));
                        if (j > 0) ang += 2 * M_PI * std::nearbyint((ph_ang[0] - ang) / (2 * M_PI));
                        ph_along[j] = along;
                        ph_ang[j] = ang;
                    }
                }
                for (int j = 0; j < 3; ++j) {
                    int i = tr[j];
                    const std::array<double, 3>& n = acc[i];
                    double ln = std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
                    if (ln == 0.0) ln = 1.0;
                    pos.push_back((float)pts[i].X()); pos.push_back((float)pts[i].Y()); pos.push_back((float)pts[i].Z());
                    nor.push_back((float)(n[0] / ln)); nor.push_back((float)(n[1] / ln)); nor.push_back((float)(n[2] / ln));
                    bool inside = th && th->lo - 1e-6 <= ph_along[j] && ph_along[j] <= th->hi + 1e-6;
                    if (inside) {
                        double phase = ph_along[j] / th->pitch + ph_ang[j] / (2 * M_PI);
                        thr.push_back((float)th->ax[0]); thr.push_back((float)th->ax[1]); thr.push_back((float)th->ax[2]);
                        thr.push_back((float)phase);
                        if (phase != 0.0) any_thread = true;
                    } else {
                        for (int k = 0; k < 4; ++k) thr.push_back(0.0f);
                    }
                }
            }
        }
        // the sharp edges (viewer._sharp_edges): an edge on no face or on one face once is drawn; a seam is not; two
        // faces meeting closer to flat than 5 degrees at the edge's middle make a tangent edge, not drawn
        const double smooth = std::cos(5.0 * (M_PI / 180.0));
        TopTools_IndexedDataMapOfShapeListOfShape amap;
        TopExp::MapShapesAndAncestors(shape, TopAbs_EDGE, TopAbs_FACE, amap);
        TopTools_IndexedMapOfShape edges;
        TopExp::MapShapes(shape, TopAbs_EDGE, edges);
        std::vector<float> lines;
        for (int ek = 1; ek <= edges.Extent(); ++ek) {
            const TopoDS_Edge& e = TopoDS::Edge(edges(ek));
            if (BRep_Tool::Degenerated(e)) continue;  // CadQuery's Edges() leaves out a cone's apex and the like
            bool draw = true;
            if (amap.Contains(e)) {
                const TopTools_ListOfShape& fl = amap.FindFromKey(e);
                std::vector<TopoDS_Face> distinct;
                int nfaces = 0;
                for (TopTools_ListIteratorOfListOfShape it(fl); it.More(); it.Next()) {
                    ++nfaces;
                    bool seen = false;
                    for (const TopoDS_Face& g : distinct) if (it.Value().IsSame(g)) seen = true;
                    if (!seen) distinct.push_back(TopoDS::Face(it.Value()));
                }
                if (distinct.size() < 2) draw = nfaces < 2;
                else {
                    try {
                        gp_Pnt mid = vy_occt_position_at(e, 0.5);
                        gp_Vec n1, n2;
                        if (vy_occt_normal_at(distinct[0], mid, n1) && vy_occt_normal_at(distinct[1], mid, n2) && n1.Dot(n2) >= smooth) draw = false;
                    } catch (...) {
                    }
                }
            }
            if (!draw) continue;
            BRepAdaptor_Curve* curve = new BRepAdaptor_Curve(e);
            if (curve->GetType() == GeomAbs_Line) {
                TopoDS_Vertex v1, v2;
                TopExp::Vertices(e, v1, v2, Standard_True);
                gp_Pnt p0 = BRep_Tool::Pnt(v1), p1 = BRep_Tool::Pnt(v2);
                for (double x : {p0.X(), p0.Y(), p0.Z(), p1.X(), p1.Y(), p1.Z()}) lines.push_back((float)x);
                continue;
            }
            double length = GCPnts_AbscissaPoint::Length(*curve);
            int n = (int)std::max(12.0, std::min(96.0, std::trunc(length / 1.2)));
            std::vector<gp_Pnt> at;
            for (int k = 0; k <= n; ++k) at.push_back(vy_occt_position_at(e, (double)k / (double)n));
            for (int k = 0; k < n; ++k)
                for (double x : {at[k].X(), at[k].Y(), at[k].Z(), at[k + 1].X(), at[k + 1].Y(), at[k + 1].Z()}) lines.push_back((float)x);
        }
        triangles = (int64_t)(pos.size() / 9);
        vy_occt_base64(f, pos);
        vy_occt_base64(f, nor);
        vy_occt_base64(f, lines);
        if (!threads.empty() && any_thread) vy_occt_base64(f, thr); else std::fputc('\n', f);
        if (std::fclose(f) != 0) ok = false;
    }
    vy_occt_out(nums, sizes, box, nbox, counts, ncounts);
    return ok ? triangles : -1;
}

// ---- cad.root_fillet, as cad_shapes.root_fillet builds it (CadQuery's calls written out in Open CASCADE's)
#include <BRepAlgoAPI_Section.hxx>
#include <BRepAlgoAPI_Common.hxx>
#include <ShapeFix_Shape.hxx>
#include <ShapeFix_Face.hxx>
#include <ShapeAnalysis.hxx>
#include <ShapeAnalysis_FreeBounds.hxx>
#include <TopTools_HSequenceOfShape.hxx>
#include <TopTools_ListOfShape.hxx>
#include <TopTools_MapOfShape.hxx>
#include <BRepAdaptor_CompCurve.hxx>
#include <GC_MakeArcOfCircle.hxx>
#include <Geom_TrimmedCurve.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepBuilderAPI_MakeWire.hxx>
#include <BRepPrimAPI_MakePrism.hxx>
#include <ShapeUpgrade_UnifySameDomain.hxx>
#include <BRepLib_FindSurface.hxx>
#include <TopTools_HArray1OfShape.hxx>
#include <BRepFill_Sweep.hxx>
#include <Law_Linear.hxx>
#include <BRepFill_ShapeLaw.hxx>
#include <BRepFill_Edge3DLaw.hxx>
#include <BRepFill_SectionPlacement.hxx>
#include <BRepFill_DataMapOfShapeHArray2OfShape.hxx>
#include <GeomFill_CorrectedFrenet.hxx>
#include <GeomFill_CurveAndTrihedron.hxx>
#include <BRepLib_MakeSolid.hxx>
#include <BOPTools_AlgoTools.hxx>
#include <TopoDS_Compound.hxx>
#include <gp_Pln.hxx>
// Python's sum() of floats (compensated, as Python 3.12 adds)
static inline double vy_occt_sum(const std::vector<double>& xs) {
    double s = 0, c = 0;
    for (double x : xs) {
        double t = s + x;
        c += std::fabs(s) >= std::fabs(x) ? (s - t) + x : (x - t) + s;
        s = t;
    }
    return s + c;
}
static inline double vy_occt_area(const TopoDS_Shape& s, gp_Pnt* centre) {
    GProp_GProps props;
    BRepGProp::SurfaceProperties(s, props);
    if (centre != nullptr) *centre = props.CentreOfMass();
    return props.Mass();
}
static inline std::vector<TopoDS_Shape> vy_occt_all(const TopoDS_Shape& s, TopAbs_ShapeEnum kind) {
    TopTools_IndexedMapOfShape m;
    TopExp::MapShapes(s, kind, m);
    std::vector<TopoDS_Shape> out;
    for (int k = 1; k <= m.Extent(); ++k) out.push_back(m(k));
    return out;
}
static inline bool vy_occt_valid(const TopoDS_Shape& s) { return (new BRepCheck_Analyzer(s))->IsValid(); }
// a face's normal at the middle of its parameters (CadQuery's Face.normalAt(), BRepGProp_Face::Normal)
static inline gp_Vec vy_occt_normal(const TopoDS_Face& f) {
    double u0, u1, v0, v1;
    BRepTools::UVBounds(f, u0, u1, v0, v1);
    gp_Pnt p;
    gp_Vec du, dv;
    (new BRepAdaptor_Surface(f))->D1(0.5 * (u0 + u1), 0.5 * (v0 + v1), p, du, dv);
    gp_Vec n = du.Crossed(dv);
    if (f.Orientation() == TopAbs_REVERSED) n.Reverse();
    return n.Normalized();
}
// the curve of a wire as CadQuery's _geomAdaptor gives it: its edge's own curve when it has one
struct vy_occt_path {
    Adaptor3d_Curve* c;
    double length;
    explicit vy_occt_path(const TopoDS_Wire& w) {
        std::vector<TopoDS_Shape> es = vy_occt_all(w, TopAbs_EDGE);
        if (es.size() == 1) c = new BRepAdaptor_Curve(TopoDS::Edge(es.back()));
        else c = new BRepAdaptor_CompCurve(w);
        length = GCPnts_AbscissaPoint::Length(*c);
    }
    double param(double d) const { return (new GCPnts_AbscissaPoint(*c, length * d, c->FirstParameter()))->Parameter(); }
    gp_Pnt at(double d) const { return c->Value(param(d)); }
    gp_Vec tangent(double d) const {
        gp_Pnt p;
        gp_Vec v;
        c->D1(param(d), p, v);
        return gp_Vec(gp_Dir(v));
    }
};
static inline gp_Pnt vy_occt_plus(const gp_Pnt& p, const gp_Vec& v) { return gp_Pnt(p.XYZ() + v.XYZ()); }
// cad_shapes._slab: a wall's mid-plane and thickness from two opposite flat sides making up most of its surface
static inline bool vy_occt_slab(const TopoDS_Shape& wall, gp_Pnt* mid, gp_Vec* n, double* t) {
    std::vector<TopoDS_Shape> faces = vy_occt_all(wall, TopAbs_FACE);
    std::vector<double> areas;
    std::vector<size_t> flats;
    for (size_t k = 0; k < faces.size(); ++k) {
        areas.push_back(vy_occt_area(faces[k], nullptr));
        if ((new BRepAdaptor_Surface(TopoDS::Face(faces[k])))->GetType() == GeomAbs_Plane) flats.push_back(k);
    }
    std::stable_sort(flats.begin(), flats.end(), [&](size_t a, size_t b) { return -areas[a] < -areas[b]; });
    double total = vy_occt_sum(areas);
    for (size_t i = 0; i < flats.size(); ++i) {
        gp_Vec na = vy_occt_normal(TopoDS::Face(faces[flats[i]]));
        for (size_t j = i + 1; j < flats.size(); ++j) {
            if (na.Dot(vy_occt_normal(TopoDS::Face(faces[flats[j]]))) < -0.9999 && areas[flats[i]] + areas[flats[j]] >= 0.5 * total) {
                gp_Pnt ca, cb;
                vy_occt_area(faces[flats[i]], &ca);
                vy_occt_area(faces[flats[j]], &cb);
                double gap = gp_Vec(ca, cb).Dot(na);
                if (std::fabs(gap) > 1e-6) {
                    *mid = vy_occt_plus(ca, na * (gap / 2));
                    *n = na;
                    *t = std::fabs(gap);
                    return true;
                }
            }
        }
    }
    return false;
}
static inline TopoDS_Shape vy_occt_cut_by_plane(const TopoDS_Shape& s, const gp_Pnt& origin, const gp_Vec& normal) {
    BRepAlgoAPI_Section* sec = new BRepAlgoAPI_Section(s, gp_Pln(origin, gp_Dir(normal)), Standard_False);
    sec->Approximation(Standard_True);
    sec->Build();
    return sec->Shape();
}
static inline TopoDS_Shape vy_occt_common(const TopoDS_Shape& a, const TopoDS_Shape& b) {
    BRepAlgoAPI_Common* c = new BRepAlgoAPI_Common(a, b);
    c->Build();
    return c->Shape();
}
// CadQuery's Wire.combine: the edges joined into wires (ShapeAnalysis_FreeBounds, tolerance 1e-9)
static inline std::vector<TopoDS_Wire> vy_occt_combine(const std::vector<TopoDS_Shape>& edges) {
    Handle(TopTools_HSequenceOfShape) in = new TopTools_HSequenceOfShape();
    Handle(TopTools_HSequenceOfShape) out = new TopTools_HSequenceOfShape();
    for (const TopoDS_Shape& e : edges) in->Append(e);
    ShapeAnalysis_FreeBounds::ConnectEdgesToWires(in, 1e-9, Standard_False, out);
    std::vector<TopoDS_Wire> wires;
    for (int k = 1; k <= out->Length(); ++k) wires.push_back(TopoDS::Wire(out->Value(k)));
    return wires;
}
// CadQuery's Face.makeFromWires of one wire: a planar face, or a null one where the wire is not planar
static inline TopoDS_Face vy_occt_planar(const TopoDS_Wire& w) {
    if (!(new BRepLib_FindSurface(w, -1, Standard_True))->Found()) return TopoDS_Face();
    ShapeFix_Shape* fix = new ShapeFix_Shape(w);
    fix->Perform();
    BRepBuilderAPI_MakeFace* mk = new BRepBuilderAPI_MakeFace(TopoDS::Wire(fix->Shape()), Standard_True);
    mk->Build();
    if (!mk->IsDone()) return TopoDS_Face();
    ShapeFix_Face* ff = new ShapeFix_Face(mk->Face());
    ff->FixOrientation();
    ff->Perform();
    return ff->Face();
}
static inline TopoDS_Shape vy_occt_moved(const TopoDS_Shape& s, const gp_Vec& v) {
    gp_Trsf m;
    m.SetTranslation(v);
    return (new BRepBuilderAPI_Transform(s, m, Standard_True))->Shape();
}
// cad_shapes._fall: how far the base falls below its tangent plane at q, `dist` across the wall
static inline double vy_occt_fall(BRepClass3d_SolidClassifier* inside, const gp_Pnt& q, const gp_Vec& n, const gp_Vec& up, double dist, double r) {
    auto in = [&](const gp_Pnt& p) {
        inside->Perform(p, 1e-6);
        return inside->State() == TopAbs_IN || inside->State() == TopAbs_ON;
    };
    gp_Pnt corner = vy_occt_plus(q, n * dist);
    if (in(corner) || !in(vy_occt_plus(corner, up * (-(2 * r))))) return 0.0;
    double lo = 0.0, hi = 2 * r;
    for (int k = 0; k < 32; ++k) {
        double m = (lo + hi) / 2;
        if (in(vy_occt_plus(corner, up * (-m)))) hi = m;
        else lo = m;
    }
    return (lo + hi) / 2;
}
// cad_shapes._ball: the rolling ball's centre and where it touches the wall and the base, in the section
static inline void vy_occt_ball(double b, double r, double fall, double* c, double* w, double* t) {
    if (fall <= 1e-9) {
        c[0] = b + r; c[1] = r; w[0] = b; w[1] = r; t[0] = b + r; t[1] = 0.0;
        return;
    }
    double rho = (b + r) * (b + r) / (2 * fall);
    if (rho <= b + 1e-9) rho = b + 1e-9;
    double vc = std::sqrt((rho + r) * (rho + r) - (b + r) * (b + r)) - rho;
    double k = rho / (rho + r);
    c[0] = b + r; c[1] = vc; w[0] = b; w[1] = vc; t[0] = (b + r) * k; t[1] = -rho + (vc + rho) * k;
}
// cad_shapes._section_ring: the fillet's section across a wall, placed by at(u, v) = p0 + n u + up v
static inline TopoDS_Wire vy_occt_ring(const gp_Pnt& p0, const gp_Vec& n, const gp_Vec& up, double b, double r, const double* falls) {
    double cl[2], wl[2], tl[2], cr[2], wr[2], tr[2];
    vy_occt_ball(b, r, falls[0], cl, wl, tl);
    vy_occt_ball(b, r, falls[1], cr, wr, tr);
    cl[0] = -cl[0]; wl[0] = -wl[0]; tl[0] = -tl[0];
    double sink = std::max(std::max(0.0, -tl[1]), -tr[1]) + 0.1 * r;
    auto at = [&](double u, double v) { return vy_occt_plus(vy_occt_plus(p0, n * u), up * v); };
    auto mid = [&](const double* c, const double* p, const double* q) {
        double dx = (p[0] - c[0]) + (q[0] - c[0]), dy = (p[1] - c[1]) + (q[1] - c[1]);
        double d = std::hypot(dx, dy);
        return at(c[0] + r * dx / d, c[1] + r * dy / d);
    };
    auto line = [](const gp_Pnt& a, const gp_Pnt& b) { return (new BRepBuilderAPI_MakeEdge(a, b))->Edge(); };
    auto arc = [](const gp_Pnt& a, const gp_Pnt& m, const gp_Pnt& b) {
        Handle(Geom_TrimmedCurve) c = (new GC_MakeArcOfCircle(a, m, b))->Value();
        return (new BRepBuilderAPI_MakeEdge(Handle(Geom_Curve)(c)))->Edge();
    };
    TopTools_ListOfShape edges;
    edges.Append(line(at(tl[0], -sink), at(tr[0], -sink)));
    edges.Append(line(at(tr[0], -sink), at(tr[0], tr[1])));
    edges.Append(arc(at(tr[0], tr[1]), mid(cr, tr, wr), at(wr[0], wr[1])));
    edges.Append(line(at(wr[0], wr[1]), at(wl[0], wl[1])));
    edges.Append(arc(at(wl[0], wl[1]), mid(cl, wl, tl), at(tl[0], tl[1])));
    edges.Append(line(at(tl[0], tl[1]), at(tl[0], -sink)));
    BRepBuilderAPI_MakeWire* mk = new BRepBuilderAPI_MakeWire();
    mk->Add(edges);
    mk->Build();
    return mk->Wire();
}
// whether a cap is oriented as the shell around it (BRepFill_PipeShell's IsSameOriented)
static inline bool vy_occt_same_oriented(const TopoDS_Shape& face, const TopoDS_Shape& shell) {
    TopExp_Explorer ex(face, TopAbs_EDGE);
    TopoDS_Shape edge = ex.Current();
    TopTools_IndexedDataMapOfShapeListOfShape m;
    TopExp::MapShapesAndAncestors(shell, TopAbs_EDGE, TopAbs_FACE, m);
    if (!m.Contains(edge)) return true;
    const TopoDS_Shape& next = m.FindFromKey(edge).First();
    TopoDS_Shape same;
    for (TopExp_Explorer e(next, TopAbs_EDGE); e.More(); e.Next())
        if (e.Current().IsSame(edge)) { same = e.Current(); break; }
    return edge.Orientation() != same.Orientation();
}
// CadQuery's Solid.sweep of a wire along a path (BRepOffsetAPI_MakePipeShell, corrected Frenet, the profile kept
// where it is) and MakeSolid: Gmsh's library has the sweep BRepFill_PipeShell runs, not that class, so it is run
// here as the class runs it, with the ends closed by plane faces on the sweep's free boundaries. For a path of several
// edges (joined) the location law is first transformed for the corners as the class's Prepare does it (made
// continuous for a transformed corner, made compatible to 0.01 rad for a mitred or round one); the root fillet's
// single-edge paths leave it out
// With `scale` the profile is scaled by that law along the path (BRepOffsetAPI_MakePipeShell's SetLaw); with capped
// false the swept faces come back as they are, a shell open at its ends.
static inline TopoDS_Shape vy_occt_pipe(const TopoDS_Wire& ring, const TopoDS_Wire& path, BRepFill_TransitionStyle mode, bool joined = false,
                                        const Handle(Law_Function)& scale = Handle(Law_Function)(), bool capped = true) {
    Handle(GeomFill_TrihedronLaw) frenet = new GeomFill_CorrectedFrenet();
    Handle(GeomFill_CurveAndTrihedron) law = new GeomFill_CurveAndTrihedron(frenet);
    Handle(BRepFill_LocationLaw) loc = new BRepFill_Edge3DLaw(path, law);
    if (joined) {
        loc->DeleteTransform();
        if (mode == BRepFill_Modified) loc->TransformInG0Law();
        else loc->TransformInCompatibleLaw(1.0e-2);
    }
    BRepFill_SectionPlacement* place = new BRepFill_SectionPlacement(loc, ring, Standard_False, Standard_False);
    TopoDS_Wire placed = TopoDS::Wire((new BRepBuilderAPI_Transform(ring, place->Transformation(), Standard_True))->Shape());
    Handle(BRepFill_SectionLaw) section = scale.IsNull() ? new BRepFill_ShapeLaw(placed, Standard_True) : new BRepFill_ShapeLaw(placed, scale, Standard_True);
    BRepFill_Sweep* sweep = new BRepFill_Sweep(section, loc, Standard_True);
    sweep->SetTolerance(1.0e-4, 1.0e-4, 1.0e-5, 1.0e-2);
    sweep->SetAngularControl(1.0e-2, 6.0);
    sweep->SetForceApproxC1(Standard_False);
    TopTools_MapOfShape* reversed = new TopTools_MapOfShape();
    BRepFill_DataMapOfShapeHArray2OfShape* tapes = new BRepFill_DataMapOfShapeHArray2OfShape();
    BRepFill_DataMapOfShapeHArray2OfShape* rails = new BRepFill_DataMapOfShapeHArray2OfShape();
    sweep->Build(*reversed, *tapes, *rails, mode, GeomAbs_C2, GeomFill_Location, 11, 100);
    if (!sweep->IsDone() || loc->GetStatus() != GeomFill_PipeOk) return TopoDS_Shape();
    TopoDS_Shape swept = sweep->Shape();
    if (!capped) return swept;
    TopExp_Explorer sx(swept, TopAbs_SHELL);
    if (!sx.More()) return TopoDS_Shape();
    TopoDS_Shell shell = TopoDS::Shell(sx.Current());
    ShapeAnalysis_FreeBounds* bounds = new ShapeAnalysis_FreeBounds(shell, Standard_False, Standard_True, Standard_False);
    BRep_Builder bb;
    for (TopExp_Explorer wx(bounds->GetClosedWires(), TopAbs_WIRE); wx.More(); wx.Next()) {
        BRepBuilderAPI_MakeFace* mk = new BRepBuilderAPI_MakeFace(TopoDS::Wire(wx.Current()), Standard_True);
        if (!mk->IsDone()) return TopoDS_Shape();
        TopoDS_Shape cap = mk->Face();
        if (!vy_occt_same_oriented(cap, shell)) cap.Reverse();
        shell.Free(Standard_True);
        bb.Add(shell, cap);
    }
    TopoDS_Solid solid = TopoDS::Solid((new BRepLib_MakeSolid(shell))->Shape());
    BRepClass3d_SolidClassifier* sc = new BRepClass3d_SolidClassifier(solid);
    sc->PerformInfinitePoint(Precision::Confusion());
    if (sc->State() == TopAbs_IN) {
        shell.Reverse();
        solid = TopoDS::Solid((new BRepLib_MakeSolid(shell))->Shape());
    }
    solid.Closed(Standard_True);
    return solid;
}
// vy_occt_sweep(): see the top of this header
static inline int64_t vy_occt_sweep() {
    TopoDS_Shape read[2];
    for (int k = 0; k < 2; ++k) {
        std::string path = vy_occt_scratch(("section" + std::to_string((long long)k)).c_str());
        BRep_Builder builder;
        bool ok = BRepTools::Read(read[k], path.c_str(), builder);
        std::remove(path.c_str());
        if (!ok) return -1;
    }
    TopExp_Explorer fx(read[0], TopAbs_FACE);
    if (!fx.More()) return -1;
    TopoDS_Wire ring = BRepTools::OuterWire(TopoDS::Face(fx.Current()));
    TopoDS_Wire path;
    try {
        BRepBuilderAPI_MakeWire* mk = new BRepBuilderAPI_MakeWire();
        for (TopExp_Explorer ex(read[1], TopAbs_EDGE); ex.More(); ex.Next()) mk->Add(TopoDS::Edge(ex.Current()));
        if (!mk->IsDone()) return -1;
        path = mk->Wire();
    } catch (...) {
        return -1;
    }
    TopoDS_Shape made;
    for (BRepFill_TransitionStyle mode : {BRepFill_Right, BRepFill_Round, BRepFill_Modified}) {
        try {
            made = vy_occt_pipe(ring, path, mode, true);
        } catch (...) {
            made = TopoDS_Shape();
        }
        if (!made.IsNull() && vy_occt_valid(made) && vy_occt_volume(made, nullptr) > 0) break;
        made = TopoDS_Shape();
    }
    if (made.IsNull()) return -1;
    int ierr = 0;
    int* dim_tags = nullptr;
    size_t n = 0;
    vy_occt_import(made, &dim_tags, &n, &ierr);
    int64_t tag = -1;
    for (size_t k = 0; k + 1 < n; k += 2)
        if (dim_tags[k] == 3 && tag < 0) tag = dim_tags[k + 1];
    if (dim_tags != nullptr) gmshFree(dim_tags);
    return ierr == 0 ? tag : -1;
}
static inline TopoDS_Shape vy_occt_fuse_two(const TopoDS_Shape& a, const TopoDS_Shape& b) {
    TopTools_ListOfShape args, tools;
    args.Append(a);
    tools.Append(b);
    BRepAlgoAPI_Fuse* f = new BRepAlgoAPI_Fuse();
    f->SetArguments(args);
    f->SetTools(tools);
    f->SetRunParallel(Standard_True);
    f->Build();
    return f->Shape();
}
// cad_shapes._fuse_all: one solid from many, fused one at a time or at once, the first that is one valid solid
// with a sensible volume kept (fused at once, Open CASCADE 7.8 can give one valid solid that has lost material)
static inline TopoDS_Shape vy_occt_fuse_all(const std::vector<TopoDS_Shape>& shapes) {
    std::vector<double> volumes;
    for (const TopoDS_Shape& s : shapes) volumes.push_back(vy_occt_volume(s, nullptr));
    double lo = volumes[0], hi = vy_occt_sum(volumes);
    for (int way : {1, 0}) {
        TopoDS_Shape out;
        try {
            if (way == 0) {
                TopTools_ListOfShape first, rest;
                first.Append(shapes[0]);
                for (size_t k = 1; k < shapes.size(); ++k) rest.Append(shapes[k]);
                BRepAlgoAPI_Fuse* fuse = new BRepAlgoAPI_Fuse();
                fuse->SetArguments(first);
                fuse->SetTools(rest);
                fuse->Build();
                if (!fuse->IsDone()) continue;
                out = fuse->Shape();
            } else {
                out = shapes[0];
                for (size_t k = 1; k < shapes.size(); ++k) out = vy_occt_fuse_two(out, shapes[k]);
            }
            if (out.IsNull()) continue;
            ShapeUpgrade_UnifySameDomain* clean = new ShapeUpgrade_UnifySameDomain(out, Standard_True, Standard_True, Standard_True);
            clean->AllowInternalEdges(Standard_False);
            clean->Build();
            out = clean->Shape();
            if (!vy_occt_valid(out)) {
                ShapeFix_Shape* fix = new ShapeFix_Shape(out);
                fix->Perform();
                out = fix->Shape();
            }
            std::vector<TopoDS_Shape> solids = vy_occt_all(out, TopAbs_SOLID);
            if (solids.size() == 1 && vy_occt_valid(solids[0])) {
                double v = vy_occt_volume(solids[0], nullptr);
                if (lo * (1 - 1e-9) <= v && v <= hi * (1 + 1e-9)) return solids[0];
            }
        } catch (...) {
        }
    }
    return TopoDS_Shape();
}
// ---- thin and scaled sweeps (cad_shapes.sweep_wall) and shells face by face (cad_shapes.hollow_by_faces)
#include <BOPAlgo_BuilderSolid.hxx>
#include <BRepAlgoAPI_BuilderAlgo.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <GeomAdaptor_Surface.hxx>
#include <GeomConvert.hxx>
#include <GeomConvert_ApproxSurface.hxx>
#include <GeomToStep_MakeBSplineSurfaceWithKnots.hxx>
#include <Geom_BSplineSurface.hxx>
#include <Geom_OffsetSurface.hxx>
#include <Interface_InterfaceModel.hxx>
#include <STEPControl_Reader.hxx>
#include <StepData_Factors.hxx>
#include <StepGeom_OffsetSurface.hxx>
#include <StepGeom_BSplineSurfaceWithKnots.hxx>
#include <StepShape_AdvancedFace.hxx>
#include <StepToGeom.hxx>
#include <TColStd_Array1OfInteger.hxx>
#include <TColStd_Array1OfReal.hxx>
#include <TColStd_Array2OfReal.hxx>
#include <TColgp_Array2OfPnt.hxx>
#include <XSControl_WorkSession.hxx>
// the first polygon of de Casteljau's construction at t (past the patch when t > 1), in homogeneous coordinates
static inline std::vector<std::array<double, 4>> vy_occt_casteljau(std::vector<std::array<double, 4>> cur, double t) {
    std::vector<std::array<double, 4>> out{cur[0]};
    while (cur.size() > 1) {
        for (size_t k = 0; k + 1 < cur.size(); ++k)
            for (int c = 0; c < 4; ++c) cur[k][c] += t * (cur[k + 1][c] - cur[k][c]);
        cur.pop_back();
        out.push_back(cur[0]);
    }
    return out;
}
// cad_shapes.continued_bspline: the B-spline surface carried on past its v ends (u ends when along_u) by d0 and d1,
// each end span continued as the same patch, so the surface is unchanged where it was and a seam stays closed
static inline Handle(Geom_BSplineSurface) vy_occt_continued(const Handle(Geom_BSplineSurface)& s, double d0, double d1, bool along_u) {
    Handle(Geom_BSplineSurface) w = Handle(Geom_BSplineSurface)::DownCast(s->Copy());
    if (along_u) w->ExchangeUV();
    int q = w->VDegree(), nk = w->NbVKnots();
    std::vector<int> keep;
    for (int j = 1; j <= nk; ++j) keep.push_back(w->VMultiplicity(j));
    if (nk > 2) {
        w->IncreaseVMultiplicity(2, q);
        w->IncreaseVMultiplicity(w->NbVKnots() - 1, q);
    }
    int nu = w->NbUPoles(), nv = w->NbVPoles();
    std::vector<double> vk;
    std::vector<int> vm;
    for (int j = 1; j <= w->NbVKnots(); ++j) {
        vk.push_back(w->VKnot(j));
        vm.push_back(w->VMultiplicity(j));
    }
    size_t L = vk.size();
    TColgp_Array2OfPnt poles(1, nu, 1, nv);
    TColStd_Array2OfReal wts(1, nu, 1, nv);
    for (int i = 1; i <= nu; ++i) {
        std::vector<std::array<double, 4>> h;
        for (int j = 1; j <= nv; ++j) {
            gp_Pnt p = w->Pole(i, j);
            double wt = w->Weight(i, j);
            h.push_back({p.X() * wt, p.Y() * wt, p.Z() * wt, wt});
        }
        if (d1 > 0) {
            std::vector<std::array<double, 4>> tail(h.begin() + (nv - q - 1), h.end());
            tail = vy_occt_casteljau(tail, (vk[L - 1] + d1 - vk[L - 2]) / (vk[L - 1] - vk[L - 2]));
            std::copy(tail.begin(), tail.end(), h.begin() + (nv - q - 1));
        }
        if (d0 > 0) {
            std::vector<std::array<double, 4>> head(h.begin(), h.begin() + q + 1);
            std::reverse(head.begin(), head.end());
            double span = vk[1] - vk[0] + (L == 2 ? d1 : 0.0);  // one span only: it already runs on by d1
            head = vy_occt_casteljau(head, (span + d0) / span);
            std::reverse(head.begin(), head.end());
            std::copy(head.begin(), head.end(), h.begin());
        }
        for (int j = 1; j <= nv; ++j) {
            const std::array<double, 4>& x = h[j - 1];
            poles.SetValue(i, j, gp_Pnt(x[0] / x[3], x[1] / x[3], x[2] / x[3]));
            wts.SetValue(i, j, x[3]);
        }
    }
    vk[0] -= d0;
    vk[L - 1] += d1;
    TColStd_Array1OfReal uk(1, w->NbUKnots()), vka(1, (int)L);
    TColStd_Array1OfInteger um(1, w->NbUKnots()), vma(1, (int)L);
    for (int i = 1; i <= w->NbUKnots(); ++i) {
        uk.SetValue(i, w->UKnot(i));
        um.SetValue(i, w->UMultiplicity(i));
    }
    for (size_t j = 0; j < L; ++j) {
        vka.SetValue((int)j + 1, vk[j]);
        vma.SetValue((int)j + 1, vm[j]);
    }
    Handle(Geom_BSplineSurface) out = new Geom_BSplineSurface(poles, wts, uk, vka, um, vma, w->UDegree(), q, w->IsUPeriodic(), Standard_False);
    if (nk > 2) {
        out->RemoveVKnot(out->NbVKnots() - 1, keep[nk - 2], 1.0e-9);
        out->RemoveVKnot(2, keep[1], 1.0e-9);
    }
    if (along_u) out->ExchangeUV();
    return out;
}
// cad_shapes._carried_face: the face's surface as a face carried on past its edges by a tenth of each parameter's
// range (not round a closed direction); a flat face as a bigger plane face, a cylinder or cone as itself
static inline TopoDS_Face vy_occt_carried(const TopoDS_Face& f) {
    const double extend = 0.1;
    Handle(Geom_Surface) surf = BRep_Tool::Surface(f);
    double u0, u1, v0, v1;
    BRepTools::UVBounds(f, u0, u1, v0, v1);
    GeomAbs_SurfaceType kind = (new BRepAdaptor_Surface(f))->GetType();
    TopoDS_Face face;
    if (kind == GeomAbs_Plane) {
        double d = (u1 - u0) * extend + (v1 - v0) * extend;
        face = (new BRepBuilderAPI_MakeFace(surf, u0 - d, u1 + d, v0 - d, v1 + d, 1.0e-7))->Face();
    } else if (kind == GeomAbs_Cylinder || kind == GeomAbs_Cone) {  // round the axis whole when it nearly goes round
        double du = (u1 - u0) * extend, dv = (v1 - v0) * extend;
        bool whole = (u1 - u0) * (1 + 2 * extend) >= 2 * M_PI - 1.0e-9;
        face = (new BRepBuilderAPI_MakeFace(surf, whole ? u0 : u0 - du, whole ? u0 + 2 * M_PI : u1 + du, v0 - dv, v1 + dv, 1.0e-7))->Face();
    } else {
        Handle(Geom_BSplineSurface) bs = GeomConvert::SurfaceToBSplineSurface(surf);
        if (!bs->IsUPeriodic() && !bs->IsUClosed()) {
            double r = bs->UKnot(bs->NbUKnots()) - bs->UKnot(1);
            bs = vy_occt_continued(bs, r * extend, r * extend, true);
        }
        if (!bs->IsVPeriodic() && !bs->IsVClosed()) {
            double r = bs->VKnot(bs->NbVKnots()) - bs->VKnot(1);
            bs = vy_occt_continued(bs, r * extend, r * extend, false);
        }
        face = (new BRepBuilderAPI_MakeFace(bs, 1.0e-7))->Face();
    }
    if (f.Orientation() != face.Orientation()) face.Reverse();
    return face;
}
// cad_shapes._offset_carried: the carried face offset by d along its outward normal
static inline TopoDS_Face vy_occt_offset_carried(const TopoDS_Face& f, double d) {
    TopoDS_Face face = vy_occt_carried(f);
    if (d == 0) return face;
    BRepOffsetAPI_MakeOffsetShape* mk = new BRepOffsetAPI_MakeOffsetShape();
    mk->PerformBySimple(face, d);
    if (!mk->IsDone()) throw Standard_Failure("a face could not be offset");
    TopExp_Explorer ex(mk->Shape(), TopAbs_FACE);
    return TopoDS::Face(ex.Current());
}
// cad_shapes._cells: the closed regions the faces divide space into, as solids of positive volume
static inline std::vector<TopoDS_Shape> vy_occt_cells(const std::vector<TopoDS_Face>& faces) {
    std::vector<TopoDS_Shape> out;
    TopTools_ListOfShape args;
    for (const TopoDS_Face& f : faces) args.Append(f);
    BRepAlgoAPI_BuilderAlgo* gf = new BRepAlgoAPI_BuilderAlgo();
    gf->SetArguments(args);
    gf->Build();
    if (!gf->IsDone()) return out;
    TopTools_ListOfShape pieces;
    for (TopExp_Explorer ex(gf->Shape(), TopAbs_FACE); ex.More(); ex.Next()) {
        pieces.Append(ex.Current().Oriented(TopAbs_FORWARD));
        pieces.Append(ex.Current().Oriented(TopAbs_REVERSED));
    }
    BOPAlgo_BuilderSolid* bs = new BOPAlgo_BuilderSolid();
    bs->SetShapes(pieces);
    bs->Perform();
    for (TopTools_ListIteratorOfListOfShape it(bs->Areas()); it.More(); it.Next())
        if (vy_occt_volume(it.Value(), nullptr) > 0) out.push_back(it.Value());
    return out;
}
// cad_shapes._point_in: a point a little way in from the middle of one of the solid's faces
static inline bool vy_occt_point_in(const TopoDS_Shape& solid, gp_Pnt* q) {
    BRepClass3d_SolidClassifier* cl = new BRepClass3d_SolidClassifier(solid);
    for (TopExp_Explorer ex(solid, TopAbs_FACE); ex.More(); ex.Next()) {
        TopoDS_Face f = TopoDS::Face(ex.Current());
        double u0, u1, v0, v1;
        BRepTools::UVBounds(f, u0, u1, v0, v1);
        gp_Pnt p;
        gp_Vec du, dv;
        (new BRepAdaptor_Surface(f))->D1(0.5 * (u0 + u1), 0.5 * (v0 + v1), p, du, dv);
        gp_Vec n = du.Crossed(dv);
        if (f.Orientation() == TopAbs_REVERSED) n.Reverse();
        if (n.Magnitude() <= 0) continue;
        n.Normalize();
        for (double step : {1.0e-2, 1.0e-3, 1.0e-4}) {
            gp_Pnt at(p.X() - n.X() * step, p.Y() - n.Y() * step, p.Z() - n.Z() * step);
            cl->Perform(at, 1.0e-9);
            if (cl->State() == TopAbs_IN) {
                *q = at;
                return true;
            }
        }
    }
    return false;
}
static inline double vy_occt_distance(const gp_Pnt& p, const TopoDS_Shape& shape) {
    BRep_Builder b;
    TopoDS_Vertex v;
    b.MakeVertex(v, p, 1e-7);
    BRepExtrema_DistShapeShape* d = new BRepExtrema_DistShapeShape(v, shape);
    return d->IsDone() ? d->Value() : 1.0e300;
}
// cad_shapes._fused: the solids fused one at a time; its one solid, or nothing
static inline TopoDS_Shape vy_occt_fused(const std::vector<TopoDS_Shape>& solids) {
    TopoDS_Shape out = solids[0];
    for (size_t k = 1; k < solids.size(); ++k) out = vy_occt_fuse_two(out, solids[k]);
    std::vector<TopoDS_Shape> one = vy_occt_all(out, TopAbs_SOLID);
    return one.size() == 1 ? one[0] : out;
}
// cad_shapes.sweep_wall: a thin sweep as Onshape makes one; each swept face offset by t_out outward and t_in inward
// and carried on to meet the others, cut off on the planes of the sweep's ends; the wall is the regions those faces
// close whose points lie no further from the swept faces than their side allows
static inline TopoDS_Shape vy_occt_sweep_wall(const TopoDS_Wire& ring, const TopoDS_Wire& path, BRepFill_TransitionStyle mode,
                                              const Handle(Law_Function)& scale, double t_in, double t_out) {
    TopoDS_Shape mid = vy_occt_pipe(ring, path, mode, true, scale, false);
    TopoDS_Shape full = vy_occt_pipe(ring, path, mode, true, scale, true);
    if (mid.IsNull() || full.IsNull()) return TopoDS_Shape();
    BRepClass3d_SolidClassifier* inside = new BRepClass3d_SolidClassifier(full);
    Bnd_Box box;
    BRepBndLib::AddOptimal(full, box, Standard_True, Standard_False);
    double size = std::sqrt(box.SquareExtent());
    std::vector<TopoDS_Face> faces;
    for (TopExp_Explorer ex(mid, TopAbs_FACE); ex.More(); ex.Next()) {
        TopoDS_Face f = TopoDS::Face(ex.Current());
        double u0, u1, v0, v1;
        BRepTools::UVBounds(f, u0, u1, v0, v1);
        gp_Pnt p;
        gp_Vec du, dv;
        (new BRepAdaptor_Surface(f))->D1(0.5 * (u0 + u1), 0.5 * (v0 + v1), p, du, dv);
        gp_Vec n = du.Crossed(dv);
        if (f.Orientation() == TopAbs_REVERSED) n.Reverse();
        n.Normalize();
        double step = 1.0e-3 * size;
        inside->Perform(gp_Pnt(p.X() + n.X() * step, p.Y() + n.Y() * step, p.Z() + n.Z() * step), 1.0e-9);
        bool out = inside->State() != TopAbs_IN;
        double a = out ? t_out : t_in, b = -(out ? t_in : t_out);
        std::vector<double> ds{std::min(a, b)};
        if (a != b) ds.push_back(std::max(a, b));
        for (double d : ds) faces.push_back(vy_occt_offset_carried(f, d));
    }
    ShapeAnalysis_FreeBounds* bounds = new ShapeAnalysis_FreeBounds(mid, Standard_False, Standard_True, Standard_False);
    for (TopExp_Explorer wx(bounds->GetClosedWires(), TopAbs_WIRE); wx.More(); wx.Next()) {
        BRepBuilderAPI_MakeFace* mk = new BRepBuilderAPI_MakeFace(TopoDS::Wire(wx.Current()), Standard_True);
        if (!mk->IsDone()) return TopoDS_Shape();
        Handle(Geom_Surface) pl = BRep_Tool::Surface(mk->Face());
        faces.push_back((new BRepBuilderAPI_MakeFace(pl, -2 * size, 2 * size, -2 * size, 2 * size, 1.0e-7))->Face());
    }
    std::vector<TopoDS_Shape> wall;
    for (const TopoDS_Shape& c : vy_occt_cells(faces)) {
        gp_Pnt q;
        if (!vy_occt_point_in(c, &q)) continue;
        inside->Perform(q, 1.0e-9);
        if (vy_occt_distance(q, mid) <= (inside->State() == TopAbs_IN ? t_in : t_out)) wall.push_back(c);
    }
    if (wall.empty()) return TopoDS_Shape();
    return vy_occt_fused(wall);
}
// vy_occt_sweep_law(scale, t_in, t_out): as vy_occt_sweep, the profile scaled evenly along the path's one edge to
// `scale` at its end (none when 0), and a thin wall (vy_occt_sweep_wall) when t_in or t_out is more than 0
static inline int64_t vy_occt_sweep_law(double scale, double t_in, double t_out) {
    TopoDS_Shape read[2];
    for (int k = 0; k < 2; ++k) {
        std::string path = vy_occt_scratch(("section" + std::to_string((long long)k)).c_str());
        BRep_Builder builder;
        bool ok = BRepTools::Read(read[k], path.c_str(), builder);
        std::remove(path.c_str());
        if (!ok) return -1;
    }
    TopExp_Explorer fx(read[0], TopAbs_FACE);
    if (!fx.More()) return -1;
    TopoDS_Wire ring = BRepTools::OuterWire(TopoDS::Face(fx.Current()));
    TopoDS_Wire path;
    std::vector<TopoDS_Shape> edges;
    try {
        BRepBuilderAPI_MakeWire* mk = new BRepBuilderAPI_MakeWire();
        for (TopExp_Explorer ex(read[1], TopAbs_EDGE); ex.More(); ex.Next()) mk->Add(TopoDS::Edge(ex.Current()));
        if (!mk->IsDone()) return -1;
        path = mk->Wire();
        edges = vy_occt_all(path, TopAbs_EDGE);
    } catch (...) {
        return -1;
    }
    Handle(Law_Function) law;
    if (scale > 0) {
        if (edges.size() != 1) return -1;
        double f0, f1;
        BRep_Tool::Range(TopoDS::Edge(edges[0]), f0, f1);
        Handle(Law_Linear) lin = new Law_Linear();
        lin->Set(f0, 1.0, f1, scale);
        law = lin;
    }
    bool thin = t_in > 0 || t_out > 0;
    TopoDS_Shape made;
    for (BRepFill_TransitionStyle mode : {BRepFill_Right, BRepFill_Round, BRepFill_Modified}) {
        try {
            made = thin ? vy_occt_sweep_wall(ring, path, mode, law, t_in, t_out) : vy_occt_pipe(ring, path, mode, true, law, true);
        } catch (...) {
            made = TopoDS_Shape();
        }
        if (!made.IsNull() && vy_occt_valid(made) && vy_occt_volume(made, nullptr) > 0) break;
        made = TopoDS_Shape();
    }
    if (made.IsNull()) return -1;
    int ierr = 0;
    int* dim_tags = nullptr;
    size_t n = 0;
    vy_occt_import(made, &dim_tags, &n, &ierr);
    int64_t tag = -1;
    for (size_t k = 0; k + 1 < n; k += 2)
        if (dim_tags[k] == 3 && tag < 0) tag = dim_tags[k + 1];
    if (dim_tags != nullptr) gmshFree(dim_tags);
    return ierr == 0 ? tag : -1;
}
// vy_occt_hollow_faces(volume, cx, cy, cz, th, axis, sign, &tags): cad_shapes.hollow_by_faces, the shell when Open
// CASCADE can offset neither the part's walls nor the part whole: each face but the open ones (those furthest
// along the axis, as CadQuery's faces(">Z") picks them) offset inward by th and carried on to meet the others, the
// open faces carried on as they are; of the regions those faces close, the inside is each whose points lie inside
// the part and further than th from every face but the open ones, and it is cut out. As vy_occt_hollow returns.
static inline int64_t vy_occt_hollow_faces(double volume, double cx, double cy, double cz, double th, int64_t axis, int64_t sign,
                                           int64_t** tags, size_t* ntags) {
    *ntags = 0;
    *tags = (int64_t*)std::malloc(sizeof(int64_t));
    int ierr = 0;
    std::string path = vy_occt_scratch("hollow");
    gmshWrite(path.c_str(), &ierr);
    TopoDS_Shape model;
    BRep_Builder builder;
    bool read = ierr == 0 && BRepTools::Read(model, path.c_str(), builder);
    std::remove(path.c_str());
    if (!read) return -1;
    TopoDS_Shape solid;
    for (TopExp_Explorer ex(model, TopAbs_SOLID); ex.More() && solid.IsNull(); ex.Next()) {
        gp_Pnt c;
        double v = vy_occt_volume(ex.Current(), &c);
        double scale = std::max(1.0, std::fabs(volume));
        if (std::fabs(v - volume) <= 1e-6 * scale && c.Distance(gp_Pnt(cx, cy, cz)) <= 1e-6 * std::max(1.0, std::cbrt(scale))) solid = ex.Current();
    }
    if (solid.IsNull()) return -1;
    TopoDS_Shape out;
    double taken = 0;
    try {
        std::vector<TopoDS_Shape> all = vy_occt_all(solid, TopAbs_FACE);
        std::vector<double> along;
        for (const TopoDS_Shape& f : all) {
            GProp_GProps props;
            BRepGProp::SurfaceProperties(f, props);
            gp_Pnt c = props.CentreOfMass();
            along.push_back(axis < 0 ? 0.0 : sign * (axis == 0 ? c.X() : axis == 1 ? c.Y() : c.Z()));
        }
        double top = along.empty() ? 0.0 : *std::max_element(along.begin(), along.end());
        std::vector<TopoDS_Face> faces;
        std::vector<TopoDS_Face> walls;  // a compound would name TopoDS_TCompound's vtable, which Gmsh's library keeps
        std::vector<TopoDS_Face> open;
        for (size_t k = 0; k < all.size(); ++k) {
            TopoDS_Face f = TopoDS::Face(all[k]);
            if (axis >= 0 && along[k] >= top - 1.0e-4) open.push_back(f);
            else {
                faces.push_back(vy_occt_offset_carried(f, -th));
                walls.push_back(f);
            }
        }
        for (const TopoDS_Face& f : open) faces.push_back(vy_occt_carried(f));
        BRepClass3d_SolidClassifier* part = new BRepClass3d_SolidClassifier(solid);
        std::vector<TopoDS_Shape> hollow;
        for (const TopoDS_Shape& c : vy_occt_cells(faces)) {
            gp_Pnt q;
            if (!vy_occt_point_in(c, &q)) continue;
            part->Perform(q, 1.0e-9);
            double d = 1.0e300;
            for (const TopoDS_Face& w : walls) d = std::min(d, vy_occt_distance(q, w));
            if (part->State() == TopAbs_IN && d > th) hollow.push_back(c);
        }
        if (hollow.empty()) return -1;
        for (const TopoDS_Shape& c : hollow) taken += vy_occt_volume(c, nullptr);
        TopoDS_Shape inner = vy_occt_fused(hollow);
        BRepAlgoAPI_Cut* cut = new BRepAlgoAPI_Cut(solid, inner);
        out = cut->Shape();
    } catch (...) {
        return -1;
    }
    if (out.IsNull()) return -1;
    int pieces = 0;
    for (TopExp_Explorer ex(out, TopAbs_SOLID); ex.More(); ex.Next()) ++pieces;
    double whole = vy_occt_volume(solid, nullptr), left = vy_occt_volume(out, nullptr);
    if (!vy_occt_valid(out) || pieces != 1 || left <= 0 || left > whole - taken + 1e-6 * whole) return -1;
    int* dim_tags = nullptr;
    size_t n = 0;
    vy_occt_import(out, &dim_tags, &n, &ierr);
    std::vector<int64_t> solids;
    for (size_t k = 0; k + 1 < n; k += 2)
        if (dim_tags[k] == 3) solids.push_back(dim_tags[k + 1]);
    if (dim_tags != nullptr) gmshFree(dim_tags);
    if (ierr != 0 || solids.empty()) return -1;
    std::free(*tags);
    *tags = (int64_t*)std::malloc(solids.size() * sizeof(int64_t));
    for (size_t k = 0; k < solids.size(); ++k) (*tags)[k] = solids[k];
    *ntags = solids.size();
    return (int64_t)solids.size();
}
// vy_occt_os_step(path, &tags): onshape_features.offset_faces_read, Onshape's STEP read with each face on an offset
// of a surface that is only continuous across a knot first given that offset as a B-spline within 1e-7 mm (Open
// CASCADE's reader would drop the face), the solids handed to Gmsh's current model: their number and tags, -2
// when no face needs it (read the file as usual), or -1 when it cannot be read
static inline int64_t vy_occt_os_step(const char* file, int64_t** tags, size_t* ntags) {
    *ntags = 0;
    *tags = (int64_t*)std::malloc(sizeof(int64_t));
    std::vector<TopoDS_Shape> shapes;
    try {
        STEPControl_Reader* r = new STEPControl_Reader();
        if (r->ReadFile(file) != IFSelect_RetDone) return -1;
        Handle(Interface_InterfaceModel) model = r->WS()->Model();
        StepData_Factors factors;
        int fixed = 0;
        for (int i = 1; i <= model->NbEntities(); ++i) {
            Handle(StepShape_AdvancedFace) e = Handle(StepShape_AdvancedFace)::DownCast(model->Value(i));
            if (e.IsNull()) continue;
            Handle(StepGeom_OffsetSurface) g = Handle(StepGeom_OffsetSurface)::DownCast(e->FaceGeometry());
            if (g.IsNull()) continue;
            Handle(Geom_Surface) base = StepToGeom::MakeSurface(g->BasisSurface(), factors);
            if (base.IsNull() || base->Continuity() != GeomAbs_C0) continue;
            GeomConvert_ApproxSurface* approx = new GeomConvert_ApproxSurface(new Geom_OffsetSurface(base, g->Distance(), Standard_True), 1.0e-7,
                                                                              GeomAbs_C1, GeomAbs_C1, 9, 9, 200, 0);
            if (!approx->HasResult()) return -1;
            GeomToStep_MakeBSplineSurfaceWithKnots* mk = new GeomToStep_MakeBSplineSurfaceWithKnots(approx->Surface(), factors);
            e->SetFaceGeometry(mk->Value());
            ++fixed;
        }
        if (fixed == 0) return -2;
        r->TransferRoots();
        for (int k = 1; k <= r->NbShapes(); ++k)
            if (!r->Shape(k).IsNull()) shapes.push_back(r->Shape(k));
    } catch (...) {
        return -1;
    }
    std::vector<int64_t> solids;
    for (const TopoDS_Shape& shape : shapes) {  // each root on its own: a compound would name TopoDS_TCompound's vtable
        int ierr = 0;
        int* dim_tags = nullptr;
        size_t n = 0;
        vy_occt_import(shape, &dim_tags, &n, &ierr);
        for (size_t k = 0; k + 1 < n; k += 2)
            if (dim_tags[k] == 3) solids.push_back(dim_tags[k + 1]);
        if (dim_tags != nullptr) gmshFree(dim_tags);
        if (ierr != 0) return -1;
    }
    if (solids.empty()) return -1;
    std::free(*tags);
    *tags = (int64_t*)std::malloc(solids.size() * sizeof(int64_t));
    for (size_t k = 0; k < solids.size(); ++k) (*tags)[k] = solids[k];
    *ntags = solids.size();
    return (int64_t)solids.size();
}
// onshape_features.boundary_gap: how far from b's faces the farthest of a's sample points lies (n by n points
// across each face's parameters, those on the face)
static inline double vy_occt_boundary_gap(const TopoDS_Shape& a, const TopoDS_Shape& b, int n = 8) {
    double worst = 0.0;
    for (TopExp_Explorer ex(a, TopAbs_FACE); ex.More(); ex.Next()) {
        TopoDS_Face f = TopoDS::Face(ex.Current());
        Handle(Geom_Surface) surf = BRep_Tool::Surface(f);
        double u0, u1, v0, v1;
        BRepTools::UVBounds(f, u0, u1, v0, v1);
        for (int i = 0; i < n; ++i)
            for (int j = 0; j < n; ++j) {
                double u = u0 + (u1 - u0) * (i + 0.5) / n, v = v0 + (v1 - v0) * (j + 0.5) / n;
                if ((new BRepClass_FaceClassifier(f, gp_Pnt2d(u, v), 1.0e-9))->State() != TopAbs_IN) continue;
                worst = std::max(worst, vy_occt_distance(surf->Value(u, v), b));
            }
    }
    return worst;
}
// vy_occt_import_gap(a, b, &nums): two BREP files' shapes as onshape_features._with_gap measures them, the larger
// of boundary_gap each way; 0, or -1 when a file cannot be read
static inline int64_t vy_occt_import_gap(const char* pa, const char* pb, double** nums, size_t* nnums) {
    *nnums = 0;
    *nums = (double*)std::malloc(sizeof(double));
    TopoDS_Shape sa, sb;
    BRep_Builder builder;
    if (!BRepTools::Read(sa, pa, builder) || !BRepTools::Read(sb, pb, builder)) return -1;
    double gap;
    try {
        gap = std::max(vy_occt_boundary_gap(sa, sb), vy_occt_boundary_gap(sb, sa));
    } catch (...) {
        return -1;
    }
    (*nums)[0] = gap;
    *nnums = 1;
    return 0;
}
// the solid of `model` with this volume and centre
static inline TopoDS_Shape vy_occt_matching(const TopoDS_Shape& model, const double* q) {
    for (TopExp_Explorer ex(model, TopAbs_SOLID); ex.More(); ex.Next()) {
        gp_Pnt c;
        double v = vy_occt_volume(ex.Current(), &c);
        double scale = std::max(1.0, std::fabs(q[0]));
        if (std::fabs(v - q[0]) <= 1e-6 * scale && c.Distance(gp_Pnt(q[1], q[2], q[3])) <= 1e-6 * std::max(1.0, std::cbrt(scale))) return ex.Current();
    }
    return TopoDS_Shape();
}
// vy_occt_root_fillet(r, solids, nbase, &tags): see the top of this header
static inline int64_t vy_occt_root_fillet(double r, const double* solids, size_t nsolids, int64_t nbase, int64_t** tags, size_t* ntags) {
    *ntags = 0;
    *tags = (int64_t*)std::malloc(sizeof(int64_t));
    int ierr = 0;
    std::string file = vy_occt_scratch("rootfillet");
    gmshWrite(file.c_str(), &ierr);
    TopoDS_Shape model;
    BRep_Builder builder;
    bool read = ierr == 0 && BRepTools::Read(model, file.c_str(), builder);
    std::remove(file.c_str());
    if (!read) return -1;
    std::vector<TopoDS_Shape> base_parts, walls;
    for (size_t k = 0; k + 3 < nsolids; k += 4) {
        TopoDS_Shape s = vy_occt_matching(model, solids + k);
        if (s.IsNull()) return -1;
        ((int64_t)(k / 4) < nbase ? base_parts : walls).push_back(s);
    }
    if (base_parts.empty() || walls.empty()) return -1;
    TopoDS_Shape base = base_parts[0];
    if (base_parts.size() > 1) {
        TopoDS_Shape c;
        BOPTools_AlgoTools::MakeContainer(TopAbs_COMPOUND, c);
        for (const TopoDS_Shape& s : base_parts) builder.Add(c, s);
        base = c;
    }
    std::vector<TopoDS_Shape> strips;
    BRepClass3d_SolidClassifier* inside = new BRepClass3d_SolidClassifier(base);
    auto in = [&](const gp_Pnt& p) {
        inside->Perform(p, 1e-6);
        return inside->State() == TopAbs_IN || inside->State() == TopAbs_ON;
    };
    TopoDS_Shape out;
    try {
        for (size_t k = 0; k < walls.size(); ++k) {
            const int64_t wall = (int64_t)k + 1;
            gp_Pnt mid;
            gp_Vec n;
            double t = 0;
            if (!vy_occt_slab(walls[k], &mid, &n, &t)) return -(10 * wall + 4);
            double b = t / 2;
            std::vector<TopoDS_Shape> edges = vy_occt_all(vy_occt_common(vy_occt_cut_by_plane(base, mid, n), walls[k]), TopAbs_EDGE);
            if (edges.empty()) return -(10 * wall + 5);
            TopoDS_Face foot;
            double most = -1;
            for (const TopoDS_Wire& w : vy_occt_combine(vy_occt_all(vy_occt_cut_by_plane(walls[k], mid, n), TopAbs_EDGE))) {
                if (!BRep_Tool::IsClosed(w)) continue;
                TopoDS_Face f = vy_occt_planar(w);
                if (f.IsNull()) return -7;
                double a = vy_occt_area(f, nullptr);
                if (a > most) { most = a; foot = f; }
            }
            if (foot.IsNull()) return -8;
            TopoDS_Shape prism = (new BRepPrimAPI_MakePrism(vy_occt_moved(foot, n * (-(b + r + 1.0))), n * (t + 2 * r + 2.0), Standard_True))->Shape();
            for (const TopoDS_Wire& path : vy_occt_combine(edges)) {
                vy_occt_path along(path);
                TopoDS_Vertex v1, v2;
                ShapeAnalysis::FindBounds(path, v1, v2);
                gp_Pnt p0 = BRep_Tool::Pnt(v1);
                gp_Vec up0 = n.Crossed(along.tangent(0)).Normalized();
                if (in(vy_occt_plus(p0, up0 * (r * 0.5)))) up0 = -up0;
                double falls[2] = {0.0, 0.0};
                int count = std::max(3, std::min(24, (int)std::ceil(along.length / std::max(r, 0.5)) + 1));
                for (int j = 0; j < count; ++j) {
                    double d = (double)j / (count - 1);
                    gp_Pnt q = along.at(d);
                    gp_Vec up = n.Crossed(along.tangent(d)).Normalized();
                    if (up.Dot(up0) < 0) up = -up;
                    falls[0] = std::max(falls[0], vy_occt_fall(inside, q, n, up, -(b + r), r));
                    falls[1] = std::max(falls[1], vy_occt_fall(inside, q, n, up, b + r, r));
                }
                TopoDS_Wire ring = vy_occt_ring(p0, n, up0, b, r, falls);
                TopoDS_Shape strip;
                for (BRepFill_TransitionStyle mode : {BRepFill_Right, BRepFill_Modified, BRepFill_Round}) {
                    try {
                        strip = vy_occt_pipe(ring, path, mode);
                    } catch (...) {
                        strip = TopoDS_Shape();
                    }
                    if (!strip.IsNull() && vy_occt_valid(strip) && vy_occt_volume(strip, nullptr) > 0) break;
                    strip = TopoDS_Shape();
                }
                if (strip.IsNull()) return -(10 * wall + 6);
                strips.push_back(vy_occt_common(strip, prism));
            }
        }
        std::vector<TopoDS_Shape> all = {base};
        for (const TopoDS_Shape& w : walls) all.push_back(w);
        for (const TopoDS_Shape& s : strips) all.push_back(s);
        out = vy_occt_fuse_all(all);
    } catch (...) {
        return -3;
    }
    if (out.IsNull()) return -3;
    if (!vy_occt_valid(out)) return -2;
    int* dim_tags = nullptr;
    size_t n = 0;
    vy_occt_import(out, &dim_tags, &n, &ierr);
    std::vector<int64_t> made;
    for (size_t k = 0; k + 1 < n; k += 2)
        if (dim_tags[k] == 3) made.push_back(dim_tags[k + 1]);
    if (dim_tags != nullptr) gmshFree(dim_tags);
    if (ierr != 0 || made.empty()) return -1;
    std::free(*tags);
    *tags = (int64_t*)std::malloc(made.size() * sizeof(int64_t));
    for (size_t k = 0; k < made.size(); ++k) (*tags)[k] = made[k];
    *ntags = made.size();
    return (int64_t)made.size();
}

#include <ChFi2d_FilletAPI.hxx>
// The direction of edge e at vertex v (along the curve as it is parametrised).
static inline gp_Vec vy_occt_tangent_at(const TopoDS_Edge& e, const TopoDS_Vertex& v) {
    BRepAdaptor_Curve* c = new BRepAdaptor_Curve(e);
    gp_Pnt p;
    gp_Vec d;
    c->D1(BRep_Tool::Parameter(v, e), p, d);
    return d;
}

static inline int64_t vy_occt_round(const char* back, double r, int64_t ok) {
    int ierr = 0;
    TopoDS_Shape made;
    int64_t code = -1;
    if (ok) {
        std::string in = vy_occt_scratch("round_in");
        gmshWrite(in.c_str(), &ierr);
        TopoDS_Shape shape;
        BRep_Builder builder;
        bool read = ierr == 0 && BRepTools::Read(shape, in.c_str(), builder);
        std::remove(in.c_str());
        TopExp_Explorer fx(shape, TopAbs_FACE);
        if (read && fx.More()) {
            TopoDS_Face face = TopoDS::Face(fx.Current());
            TopoDS_Wire outer = BRepTools::OuterWire(face);
            Handle(Geom_Plane) pl = Handle(Geom_Plane)::DownCast(BRep_Tool::Surface(face));
            // the edges in the order the wire runs, each corner the first vertex of its edge
            std::vector<TopoDS_Edge> all;
            for (TopoDS_Iterator it(outer); it.More(); it.Next())
                if (it.Value().ShapeType() == TopAbs_EDGE) all.push_back(TopoDS::Edge(it.Value()));
            std::vector<bool> used(all.size(), false);
            std::vector<TopoDS_Edge> es;
            size_t at = 0;
            for (size_t step = 0; step < all.size(); ++step) {
                used[at] = true;
                es.push_back(all[at]);
                TopoDS_Vertex last = TopExp::LastVertex(all[at], Standard_True);
                size_t next = all.size();
                for (size_t j = 0; j < all.size() && next == all.size(); ++j)
                    if (!used[j] && TopExp::FirstVertex(all[j], Standard_True).IsSame(last)) next = j;
                if (next == all.size()) break;
                at = next;
            }
            size_t n = es.size();
            std::vector<TopoDS_Vertex> vs;
            std::vector<bool> sharp(n, false);
            int64_t nsharp = 0;
            for (size_t k = 0; k < n; ++k) {
                TopoDS_Vertex v = TopExp::FirstVertex(es[k], Standard_True);
                vs.push_back(v);
                const TopoDS_Edge& before = es[(k + n - 1) % n];
                bool meets = n > 1 && TopExp::LastVertex(before, Standard_True).IsSame(v);
                if (!meets) continue;
                gp_Vec a = vy_occt_tangent_at(before, v), b = vy_occt_tangent_at(es[k], v);
                double c = (a.Magnitude() > 0 && b.Magnitude() > 0) ? std::min(1.0, std::fabs(a.Dot(b)) / (a.Magnitude() * b.Magnitude())) : 1.0;
                if (std::acos(c) * 180.0 / M_PI > 1.0) {
                    sharp[k] = true;
                    ++nsharp;
                }
            }
            if (n != all.size()) code = -1;
            else if (nsharp == 0) code = -2;
            else {
                code = -(1000 + nsharp);
                try {
                    std::vector<TopoDS_Edge> fillets(n);
                    bool good = !pl.IsNull();
                    for (size_t k = 0; k < n && good; ++k) {
                        if (!sharp[k]) continue;
                        size_t a = (k + n - 1) % n;
                        gp_Pnt corner = BRep_Tool::Pnt(vs[k]);
                        ChFi2d_FilletAPI* f = new ChFi2d_FilletAPI(es[a], es[k], pl->Pln());
                        if (!f->Perform(r) || f->NbResults(corner) < 1) { good = false; break; }
                        TopoDS_Edge ea, eb;
                        fillets[k] = f->Result(corner, ea, eb);
                        if (fillets[k].IsNull() || ea.IsNull() || eb.IsNull()) { good = false; break; }
                        es[a] = ea;
                        es[k] = eb;
                    }
                    if (good) {
                        BRepBuilderAPI_MakeWire* mw = new BRepBuilderAPI_MakeWire();
                        for (size_t k = 0; k < n; ++k) {
                            if (sharp[k]) mw->Add(fillets[k]);
                            mw->Add(es[k]);
                        }
                        if (mw->IsDone()) {
                            TopoDS_Face f1 = vy_occt_planar(mw->Wire());
                            if (!f1.IsNull() && vy_occt_valid(f1) && vy_occt_area(f1, nullptr) > 0) {
                                made = vy_occt_planar(BRepTools::OuterWire(f1));
                                code = 0;
                            } else code = -(2000 + nsharp);
                        }
                    }
                } catch (...) {
                    code = -(1000 + nsharp);
                }
            }
        }
    }
    gmshModelRemove(&ierr);
    gmshModelSetCurrent(back, &ierr);
    if (made.IsNull()) return code == 0 ? -1 : code;
    int* dim_tags = nullptr;
    size_t nt = 0;
    vy_occt_import(made, &dim_tags, &nt, &ierr);
    int64_t tag = -1;
    for (size_t k = 0; k + 1 < nt; k += 2)
        if (dim_tags[k] == 2 && tag < 0) tag = dim_tags[k + 1];
    if (dim_tags != nullptr) gmshFree(dim_tags);
    return ierr == 0 ? tag : -1;
}

/* daponte import in the native compiler (cad_import.py, item 191): what the converter asks of the part in Gmsh's
   current model, which the worker read from a STEP file and may have turned onto Z. */

// The model's first solid (null when it has none) and how many solids it holds.
static inline TopoDS_Shape vy_occt_model_solid(int64_t* solids) {
    *solids = 0;
    std::string path = vy_occt_scratch("faces");
    int ierr = 0;
    gmshWrite(path.c_str(), &ierr);
    TopoDS_Shape shape;
    BRep_Builder builder;
    bool read = ierr == 0 && BRepTools::Read(shape, path.c_str(), builder);
    std::remove(path.c_str());
    TopoDS_Shape first;
    if (!read) { *solids = -1; return first; }
    for (TopExp_Explorer ex(shape, TopAbs_SOLID); ex.More(); ex.Next()) {
        if (*solids == 0) first = ex.Current();
        ++*solids;
    }
    return first;
}

// vy_occt_import_faces(&nums): the solids in the model (its value; -1 when it cannot be read), then the first
// solid's box as CadQuery's BoundingBox gives it (AddOptimal: x0 y0 z0 x1 y1 z1), then 8 numbers for each face in
// the order solid.Faces() gives them: its kind (0 a plane, 1 a cylinder, 2 a cone, 3 a sphere, 4 a torus, 5 a
// freeform surface: B-spline, Bezier, offset or other; 6 any other kind, such as a surface of revolution), a
// direction (a plane's normal, the axis of the others; 0 0 0 for a sphere), a point (on the plane, on the axis, a
// sphere's centre) and a size (a cylinder's or sphere's radius, a cone's half angle, a torus's major radius).
static inline int64_t vy_occt_import_faces(double** nums, size_t* nnums) {
    int64_t solids = 0;
    TopoDS_Shape s = vy_occt_model_solid(&solids);
    std::vector<double> out;
    if (solids > 0) {
        Bnd_Box box;
        BRepBndLib::AddOptimal(s, box, Standard_True, Standard_False);
        double x0, y0, z0, x1, y1, z1;
        box.Get(x0, y0, z0, x1, y1, z1);
        double b[6] = {x0, y0, z0, x1, y1, z1};
        out.insert(out.end(), b, b + 6);
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(s, TopAbs_FACE, faces);
        for (int k = 1; k <= faces.Extent(); ++k) {
            BRepAdaptor_Surface* pa = new BRepAdaptor_Surface(TopoDS::Face(faces(k)));
            BRepAdaptor_Surface& a = *pa;
            double row[8] = {6, 0, 0, 0, 0, 0, 0, 0};
            auto axis = [&](const gp_Ax1& ax, double size, double kind) {
                gp_Dir d = ax.Direction();
                gp_Pnt o = ax.Location();
                double r[8] = {kind, d.X(), d.Y(), d.Z(), o.X(), o.Y(), o.Z(), size};
                std::copy(r, r + 8, row);
            };
            switch (a.GetType()) {
                case GeomAbs_Plane: axis(a.Plane().Axis(), 0.0, 0); break;
                case GeomAbs_Cylinder: axis(a.Cylinder().Axis(), a.Cylinder().Radius(), 1); break;
                case GeomAbs_Cone: axis(a.Cone().Axis(), a.Cone().SemiAngle(), 2); break;
                case GeomAbs_Sphere: {
                    gp_Pnt c = a.Sphere().Location();
                    double r[8] = {3, 0, 0, 0, c.X(), c.Y(), c.Z(), a.Sphere().Radius()};
                    std::copy(r, r + 8, row);
                    break;
                }
                case GeomAbs_Torus: axis(a.Torus().Axis(), a.Torus().MajorRadius(), 4); break;
                case GeomAbs_BSplineSurface: case GeomAbs_BezierSurface: case GeomAbs_OffsetSurface: case GeomAbs_OtherSurface:
                    row[0] = 5; break;
                default: break;
            }
            out.insert(out.end(), row, row + 8);
        }
    }
    *nnums = out.size();
    *nums = (double*)std::malloc(sizeof(double) * (out.size() > 0 ? out.size() : 1));
    for (size_t k = 0; k < out.size(); ++k) (*nums)[k] = out[k];
    return solids;
}

// One wire as cad_import._loop reads it, appended: counts gets 0 for a whole circle (nums: x y r) or 1 and the
// number of segments (nums: the start x y, then for each segment its kind, 0 a line, 1 an arc, 2 another curve,
// the end x y and an arc's middle x y). proj: 0 a point's (x, y); 1 (max(0, x - x0), z), the half section.
static inline void vy_occt_loop(const TopoDS_Wire& w, int proj, double x0, std::vector<double>& nums, std::vector<int64_t>& counts) {
    auto P = [&](const gp_Pnt& q, double& u, double& v) {
        if (proj == 0) { u = q.X(); v = q.Y(); } else { u = std::max(0.0, q.X() - x0); v = q.Z(); }
    };
    std::vector<std::pair<TopoDS_Edge, bool>> edges;
    BRepTools_WireExplorer* wx = new BRepTools_WireExplorer(w);
    for (; wx->More(); wx->Next()) edges.push_back({wx->Current(), wx->Orientation() == TopAbs_REVERSED});
    if (edges.size() == 1) {
        BRepAdaptor_Curve& c = *(new BRepAdaptor_Curve(edges[0].first));
        if (c.GetType() == GeomAbs_Circle && std::fabs(c.LastParameter() - c.FirstParameter() - 2 * M_PI) < 1e-9) {
            double u, v;
            P(c.Circle().Location(), u, v);
            counts.push_back(0);
            nums.push_back(u); nums.push_back(v); nums.push_back(c.Circle().Radius());
            return;
        }
    }
    counts.push_back(1);
    counts.push_back((int64_t)edges.size());
    bool first = true;
    for (const auto& er : edges) {
        BRepAdaptor_Curve& c = *(new BRepAdaptor_Curve(er.first));
        double a = c.FirstParameter(), b = c.LastParameter();
        gp_Pnt p0 = c.Value(er.second ? b : a), p1 = c.Value(er.second ? a : b), m = c.Value((a + b) / 2);
        double u, v;
        if (first) { P(p0, u, v); nums.push_back(u); nums.push_back(v); first = false; }
        nums.push_back(c.GetType() == GeomAbs_Line ? 0 : c.GetType() == GeomAbs_Circle ? 1 : 2);
        P(p1, u, v); nums.push_back(u); nums.push_back(v);
        P(m, u, v); nums.push_back(u); nums.push_back(v);
    }
}

// vy_occt_import_loops(kind, a, x0, y0, &nums, &counts): the model's first solid cut by a plane and its section's
// faces as loops (cad_import._layers, _profile): kind 0, the level plane z = a (CadQuery's section(a): the infinite
// plane in common with the solid), each point's (x, y); kind 1, the half plane from the axis through (x0, y0) along
// z toward +x, each point's (radius, z). counts: the faces, then for each its loops and each loop as vy_occt_loop
// writes it, the outer first. The value is the number of faces, -1 when the cut fails.
static inline int64_t vy_occt_import_loops(int64_t kind, double a, double x0, double y0, double** nums, size_t* nnums, int64_t** counts, size_t* ncounts) {
    int64_t solids = 0;
    TopoDS_Shape s = vy_occt_model_solid(&solids);
    std::vector<double> ns;
    std::vector<int64_t> cs;
    int64_t made = -1;
    if (solids > 0) {
        TopoDS_Shape cutter;
        if (kind == 0) {
            cutter = (new BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, a), gp_Dir(0, 0, 1))))->Face();
        } else {
            Bnd_Box box;
            BRepBndLib::AddOptimal(s, box, Standard_True, Standard_False);
            double bx0, by0, bz0, bx1, by1, bz1;
            box.Get(bx0, by0, bz0, bx1, by1, bz1);
            double r = std::max(std::max(std::fabs(bx1 - x0), std::fabs(bx0 - x0)), std::max(std::fabs(by1 - y0), std::fabs(by0 - y0))) + 1;
            BRepBuilderAPI_MakePolygon* poly = new BRepBuilderAPI_MakePolygon(gp_Pnt(x0, y0, bz0 - 1), gp_Pnt(x0 + r, y0, bz0 - 1), gp_Pnt(x0 + r, y0, bz1 + 1), gp_Pnt(x0, y0, bz1 + 1), Standard_True);
            cutter = (new BRepBuilderAPI_MakeFace(poly->Wire()))->Face();
        }
        BRepAlgoAPI_Common* op = new BRepAlgoAPI_Common(s, cutter);
        if (op->IsDone()) {
            TopTools_IndexedMapOfShape faces;
            TopExp::MapShapes(op->Shape(), TopAbs_FACE, faces);
            made = faces.Extent();
            cs.push_back(made);
            for (int k = 1; k <= faces.Extent(); ++k) {
                const TopoDS_Face& f = TopoDS::Face(faces(k));
                TopoDS_Wire outer = BRepTools::OuterWire(f);
                std::vector<TopoDS_Wire> inner;
                for (TopExp_Explorer ex(f, TopAbs_WIRE); ex.More(); ex.Next())
                    if (!ex.Current().IsSame(outer)) inner.push_back(TopoDS::Wire(ex.Current()));
                cs.push_back(1 + (int64_t)inner.size());
                vy_occt_loop(outer, (int)kind, x0, ns, cs);
                for (const TopoDS_Wire& w : inner) vy_occt_loop(w, (int)kind, x0, ns, cs);
            }
        }
    }
    *nnums = ns.size();
    *nums = (double*)std::malloc(sizeof(double) * (ns.size() > 0 ? ns.size() : 1));
    for (size_t k = 0; k < ns.size(); ++k) (*nums)[k] = ns[k];
    *ncounts = cs.size();
    *counts = (int64_t*)std::malloc(sizeof(int64_t) * (cs.size() > 0 ? cs.size() : 1));
    for (size_t k = 0; k < cs.size(); ++k) (*counts)[k] = cs[k];
    return made;
}

// A solid's volume by adaptive integration to a relative 1e-9 (cad_import._volume).
static inline double vy_occt_fine_volume(const TopoDS_Shape& s) {
    GProp_GProps g;
    BRepGProp::VolumeProperties(s, g, 1e-9, Standard_False, Standard_False);
    return g.Mass();
}

// a minus b with faces within 0.1 um taken as one, its volume; -1 when the boolean fails (cad_import._cut_volume)
static inline double vy_occt_cut_volume(const TopoDS_Shape& a, const TopoDS_Shape& b) {
    TopTools_ListOfShape args, tools;
    args.Append(a);
    tools.Append(b);
    BRepAlgoAPI_Cut* op = new BRepAlgoAPI_Cut();
    op->SetArguments(args);
    op->SetTools(tools);
    op->SetFuzzyValue(1e-4);
    op->Build();
    if (!op->IsDone()) return -1;
    return vy_occt_fine_volume(op->Shape());
}

// Whether p is inside s by the parity of five rays' crossings, face by face (cad_import._inside_by_rays): 1, 0, or
// -1 when the rays do not say (a tie, or none done).
static inline int vy_occt_inside_by_rays(const std::vector<IntCurvesFace_Intersector*>& faces, const gp_Pnt& p) {
    static const double dirs[5][3] = {{0.5773, 0.5774, 0.5774}, {-0.3, 0.8, 0.52}, {0.71, -0.2, -0.675}, {-0.45, -0.62, 0.643}, {0.11, 0.33, -0.937}};
    int votes = 0, inside = 0;
    for (const auto& d : dirs) {
        gp_Lin line(p, gp_Dir(d[0], d[1], d[2]));
        int hits = 0;
        bool done = true;
        for (IntCurvesFace_Intersector* f : faces) {
            f->Perform(line, 1e-6, 1e9);
            if (!f->IsDone()) { done = false; break; }
            hits += f->NbPnt();
        }
        if (!done) continue;
        ++votes;
        inside += hits % 2;
    }
    if (votes == 0 || 2 * inside == votes) return -1;
    return 2 * inside > votes ? 1 : 0;
}

// vy_occt_import_differ(a, b, &nums): two BREP files' first solids compared (cad_import.compare): their volumes,
// what a has that b has not and what b has that a has not (-1 when the boolean fails), how far apart their boxes'
// sides are, and, when the volumes and boxes agree but the booleans say a large part is not shared, how many of
// 20,000 points spread over a's box one holds and the other not (-1 when not counted). The value is 0, or -1 when a
// file cannot be read or holds no solid.
static inline int64_t vy_occt_import_differ_as(const char* pa, const char* pb, int64_t nurbs, double** nums, size_t* nnums) {
    *nnums = 0;
    *nums = (double*)std::malloc(sizeof(double) * 6);
    TopoDS_Shape sa, sb;
    BRep_Builder builder;
    if (!BRepTools::Read(sa, pa, builder) || !BRepTools::Read(sb, pb, builder)) return -1;
    TopExp_Explorer ea(sa, TopAbs_SOLID), eb(sb, TopAbs_SOLID);
    if (!ea.More() || !eb.More()) return -1;
    TopoDS_Shape a = ea.Current(), b = eb.Current();
    if (nurbs) {  // onshape_features._nurbs: B-spline faces, which Open CASCADE measures well (offset faces it does not)
        try {
            a = (new BRepBuilderAPI_NurbsConvert(a, Standard_True))->Shape();
            b = (new BRepBuilderAPI_NurbsConvert(b, Standard_True))->Shape();
        } catch (...) {
            return -1;
        }
    }
    double va = vy_occt_fine_volume(a), vb = vy_occt_fine_volume(b);
    double extra = vy_occt_cut_volume(b, a), missing = vy_occt_cut_volume(a, b);
    Bnd_Box ba, bb;
    BRepBndLib::AddOptimal(a, ba, Standard_True, Standard_False);
    BRepBndLib::AddOptimal(b, bb, Standard_True, Standard_False);
    double a0[6], b0[6];
    ba.Get(a0[0], a0[1], a0[2], a0[3], a0[4], a0[5]);
    bb.Get(b0[0], b0[1], b0[2], b0[3], b0[4], b0[5]);
    double box = 0;
    for (int k = 0; k < 6; ++k) box = std::max(box, std::fabs(a0[k] - b0[k]));
    double disagree = -1;
    bool failed = extra < 0 || missing < 0;
    if ((failed || extra + missing > 0.01 * va) && std::fabs(va - vb) <= 1e-6 * va && box <= 1e-5) {
        BRepClass3d_SolidClassifier* ca = new BRepClass3d_SolidClassifier(a);
        BRepClass3d_SolidClassifier* cb = new BRepClass3d_SolidClassifier(b);
        std::vector<IntCurvesFace_Intersector*> fa, fb;
        TopTools_IndexedMapOfShape ma, mb;
        TopExp::MapShapes(a, TopAbs_FACE, ma);
        TopExp::MapShapes(b, TopAbs_FACE, mb);
        for (int k = 1; k <= ma.Extent(); ++k) fa.push_back(new IntCurvesFace_Intersector(TopoDS::Face(ma(k)), 1e-7, Standard_True, Standard_True));
        for (int k = 1; k <= mb.Extent(); ++k) fb.push_back(new IntCurvesFace_Intersector(TopoDS::Face(mb(k)), 1e-7, Standard_True, Standard_True));
        uint64_t seed = 191;
        auto uniform = [&](double lo, double hi) {
            seed = seed * 6364136223846793005ULL + 1442695040888963407ULL;
            return lo + (hi - lo) * ((double)(seed >> 11) / 9007199254740992.0);
        };
        int bad = 0;
        for (int i = 0; i < 20000; ++i) {
            gp_Pnt p(uniform(a0[0], a0[3]), uniform(a0[1], a0[4]), uniform(a0[2], a0[5]));
            ca->Perform(p, 1e-4);
            cb->Perform(p, 1e-4);
            TopAbs_State sa2 = ca->State(), sb2 = cb->State();
            if (sa2 == TopAbs_ON || sb2 == TopAbs_ON) continue;
            if ((sa2 == TopAbs_IN) != (sb2 == TopAbs_IN)) {
                int ra = vy_occt_inside_by_rays(fa, p), rb = vy_occt_inside_by_rays(fb, p);
                bad += (ra < 0 || rb < 0 || ra != rb) ? 1 : 0;
            }
        }
        disagree = bad;
    }
    double r[6] = {va, vb, extra, missing, box, disagree};
    for (int k = 0; k < 6; ++k) (*nums)[k] = r[k];
    *nnums = 6;
    return 0;
}
static inline int64_t vy_occt_import_differ(const char* pa, const char* pb, double** nums, size_t* nnums) {
    return vy_occt_import_differ_as(pa, pb, 0, nums, nnums);
}


// vy_occt_import_extents(&nums): for each face of the model's first solid, in the order vy_occt_import_faces gives
// them, its box (AddOptimal, as CadQuery's Face.BoundingBox: x0 y0 z0 x1 y1 z1) and a seventh number: a torus's
// minor radius, a cone's reference radius, 0 for the others (cad_import._blend_groups, _side_holes). -1 when there
// is no solid.
static inline int64_t vy_occt_import_extents(double** nums, size_t* nnums) {
    int64_t solids = 0;
    TopoDS_Shape s = vy_occt_model_solid(&solids);
    std::vector<double> out;
    if (solids > 0) {
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(s, TopAbs_FACE, faces);
        for (int k = 1; k <= faces.Extent(); ++k) {
            Bnd_Box box;
            BRepBndLib::AddOptimal(faces(k), box, Standard_True, Standard_False);
            double x0, y0, z0, x1, y1, z1;
            box.Get(x0, y0, z0, x1, y1, z1);
            BRepAdaptor_Surface* pa = new BRepAdaptor_Surface(TopoDS::Face(faces(k)));
            double third = pa->GetType() == GeomAbs_Torus ? pa->Torus().MinorRadius() : pa->GetType() == GeomAbs_Cone ? pa->Cone().RefRadius() : 0.0;
            double row[7] = {x0, y0, z0, x1, y1, z1, third};
            out.insert(out.end(), row, row + 7);
        }
    } else solids = -1;
    *nnums = out.size();
    *nums = (double*)std::malloc(sizeof(double) * (out.size() > 0 ? out.size() : 1));
    for (size_t k = 0; k < out.size(); ++k) (*nums)[k] = out[k];
    return solids;
}

// vy_occt_import_defeatured(path, faces, &nums): the model's first solid with the faces numbered (from 1, in
// vy_occt_import_faces' order) removed and the faces around grown to close it, written to path in Open CASCADE's
// format: the solids it holds, or -1 when it failed; nums the part's volume and the first result solid's (as
// CadQuery's Volume()). The removal is Open CASCADE's BRepAlgoAPI_Defeaturing, as cad_import._blended and
// _side_holes use, reached through Gmsh's model.occ.defeature: the Open CASCADE inside Gmsh's library keeps that
// class's vtable to itself, so it can't be made here. The faces go over to Gmsh's by centre and area.
static inline int64_t vy_occt_import_defeatured(const char* path, const double* faces, size_t nfaces, double** nums, size_t* nnums) {
    *nnums = 0;
    *nums = (double*)std::malloc(sizeof(double) * 2);
    int64_t solids = 0;
    TopoDS_Shape s = vy_occt_model_solid(&solids);
    if (solids <= 0) return -1;
    TopTools_IndexedMapOfShape fm;
    TopExp::MapShapes(s, TopAbs_FACE, fm);
    int ierr = 0;
    char* back = nullptr;
    gmshModelGetCurrent(&back, &ierr);
    std::string back_name = back != nullptr ? back : "";
    if (back != nullptr) gmshFree(back);
    gmshModelAdd("daponte-defeature", &ierr);
    int64_t n = -1;
    int* dim_tags = nullptr;
    size_t ndt = 0;
    vy_occt_import(s, &dim_tags, &ndt, &ierr);
    std::vector<int> volumes;
    for (size_t k = 0; k + 1 < ndt; k += 2) if (dim_tags[k] == 3) volumes.push_back(dim_tags[k + 1]);
    if (dim_tags != nullptr) gmshFree(dim_tags);
    int* ftags = nullptr;
    size_t nft = 0;
    if (ierr == 0 && !volumes.empty()) gmshModelOccGetEntities(&ftags, &nft, 2, &ierr);
    std::vector<int> tags;
    std::vector<double> gm;  // x y z area for each of Gmsh's faces
    for (size_t k = 0; ierr == 0 && k + 1 < nft; k += 2) {
        double x = 0, y = 0, z = 0, a = 0;
        gmshModelOccGetCenterOfMass(2, ftags[k + 1], &x, &y, &z, &ierr);
        gmshModelOccGetMass(2, ftags[k + 1], &a, &ierr);
        tags.push_back(ftags[k + 1]);
        gm.push_back(x); gm.push_back(y); gm.push_back(z); gm.push_back(a);
    }
    if (ftags != nullptr) gmshFree(ftags);
    std::vector<int> remove;
    bool matched = ierr == 0 && !tags.empty();
    for (size_t k = 0; matched && k < nfaces; ++k) {
        int i = (int)std::llround(faces[k]);
        if (i < 1 || i > fm.Extent()) continue;
        GProp_GProps g;
        BRepGProp::SurfaceProperties(fm(i), g);
        gp_Pnt c = g.CentreOfMass();
        double a = g.Mass(), best = 1e300;
        int at = -1;
        for (size_t j = 0; j < tags.size(); ++j) {
            double d = std::sqrt((gm[4 * j] - c.X()) * (gm[4 * j] - c.X()) + (gm[4 * j + 1] - c.Y()) * (gm[4 * j + 1] - c.Y()) +
                                 (gm[4 * j + 2] - c.Z()) * (gm[4 * j + 2] - c.Z())) + std::fabs(gm[4 * j + 3] - a) / std::max(1e-9, std::sqrt(std::fabs(a)));
            if (d < best) { best = d; at = (int)j; }
        }
        if (at < 0 || best > 1e-6 * std::max(1.0, std::sqrt(std::fabs(a)))) matched = false;
        else remove.push_back(tags[at]);
    }
    if (matched) {
        int* out = nullptr;
        size_t nout = 0;
        try {
            gmshModelOccDefeature(volumes.data(), volumes.size(), remove.data(), remove.size(), &out, &nout, 1, &ierr);
        } catch (...) { ierr = 1; }
        if (out != nullptr) gmshFree(out);
        if (ierr == 0) gmshModelOccSynchronize(&ierr);
        if (ierr == 0) gmshWrite(path, &ierr);
        TopoDS_Shape r;
        BRep_Builder builder;
        if (ierr == 0 && BRepTools::Read(r, path, builder)) {
            n = 0;
            TopoDS_Shape first;
            for (TopExp_Explorer ex(r, TopAbs_SOLID); ex.More(); ex.Next()) { if (n == 0) first = ex.Current(); ++n; }
            GProp_GProps pin, pout;
            BRepGProp::VolumeProperties(s, pin);
            (*nums)[0] = pin.Mass();
            (*nums)[1] = 0;
            if (n > 0) { BRepGProp::VolumeProperties(first, pout); (*nums)[1] = pout.Mass(); }
            *nnums = 2;
        }
    }
    gmshModelRemove(&ierr);
    gmshModelSetCurrent(back_name.c_str(), &ierr);
    return n;
}

// vy_occt_import_states(points, &nums): where each point (x y z in turn) lies against the model's first solid, to
// 1e-6 (cad_import._side_holes' open_at): 0 inside, 1 outside, 2 on its boundary, 3 unknown; -1 with no solid.
static inline int64_t vy_occt_import_states(const double* pts, size_t npts, double** nums, size_t* nnums) {
    *nnums = 0;
    *nums = (double*)std::malloc(sizeof(double) * (npts / 3 + 1));
    int64_t solids = 0;
    TopoDS_Shape s = vy_occt_model_solid(&solids);
    if (solids <= 0) return -1;
    BRepClass3d_SolidClassifier* c = new BRepClass3d_SolidClassifier(s);
    for (size_t k = 0; k + 2 < npts; k += 3) {
        c->Perform(gp_Pnt(pts[k], pts[k + 1], pts[k + 2]), 1e-6);
        TopAbs_State st = c->State();
        (*nums)[(*nnums)++] = st == TopAbs_IN ? 0 : st == TopAbs_OUT ? 1 : st == TopAbs_ON ? 2 : 3;
    }
    return 0;
}

// vy_occt_import_edge_points(base, groups, &nums): the edges of the solid in the file base (the part without its
// fillets and chamfers) that are not on the model's first solid (rounded or bevelled away), each by the point at
// half its length (CadQuery's positionAt(0.5)) and the group nearest it (groups: for each face of the model's solid,
// in vy_occt_import_faces' order, its group, or -1), as x y z group (cad_import._blended). -1 when a solid is missing.
static inline int64_t vy_occt_import_edge_points(const char* base, const double* groups, size_t ngroups, double** nums, size_t* nnums) {
    *nnums = 0;
    *nums = (double*)std::malloc(sizeof(double));
    int64_t solids = 0;
    TopoDS_Shape s = vy_occt_model_solid(&solids);
    TopoDS_Shape b0;
    BRep_Builder builder;
    if (solids <= 0 || !BRepTools::Read(b0, base, builder)) return -1;
    TopExp_Explorer eb(b0, TopAbs_SOLID);
    if (!eb.More()) return -1;
    TopoDS_Shape b = eb.Current();
    TopTools_IndexedMapOfShape fm, em;
    TopExp::MapShapes(s, TopAbs_FACE, fm);
    TopExp::MapShapes(b, TopAbs_EDGE, em);
    int ng = 0;
    for (size_t k = 0; k < ngroups; ++k) ng = std::max(ng, (int)std::llround(groups[k]) + 1);
    BRepClass3d_SolidClassifier* on_part = new BRepClass3d_SolidClassifier(s);
    std::vector<double> out;
    for (int k = 1; k <= em.Extent(); ++k) {
        BRepAdaptor_Curve* pc = new BRepAdaptor_Curve(TopoDS::Edge(em(k)));
        double len = GCPnts_AbscissaPoint::Length(*pc);
        GCPnts_AbscissaPoint* ap = new GCPnts_AbscissaPoint(*pc, len * 0.5, pc->FirstParameter());
        gp_Pnt m = pc->Value(ap->Parameter());
        on_part->Perform(m, 1e-5);
        if (on_part->State() == TopAbs_ON) continue;
        TopoDS_Vertex v = TopoDS::Vertex((new BRepBuilderAPI_MakeVertex(m))->Shape());
        int best = -1;
        double bestd = 0;
        for (int g = 0; g < ng; ++g) {
            double d = -1;
            for (int f = 1; f <= fm.Extent() && (size_t)(f - 1) < ngroups; ++f) {
                if ((int)std::llround(groups[f - 1]) != g) continue;
                BRepExtrema_DistShapeShape* dist = new BRepExtrema_DistShapeShape(fm(f), v);
                double x = dist->Value();
                if (d < 0 || x < d) d = x;
            }
            if (d >= 0 && (best < 0 || d < bestd)) { best = g; bestd = d; }
        }
        out.push_back(m.X()); out.push_back(m.Y()); out.push_back(m.Z()); out.push_back(best);
    }
    std::free(*nums);
    *nnums = out.size();
    *nums = (double*)std::malloc(sizeof(double) * (out.size() > 0 ? out.size() : 1));
    for (size_t k = 0; k < out.size(); ++k) (*nums)[k] = out[k];
    return 0;
}


// ---- daponte import: angled holes and bosses, turned parts with features, assemblies (item 191p)
#include <STEPCAFControl_Reader.hxx>
#include <TDocStd_Document.hxx>
#include <XCAFDoc_DocumentTool.hxx>
#include <XCAFDoc_ShapeTool.hxx>
#include <TDF_LabelSequence.hxx>
#include <TDF_Tool.hxx>
#include <TDataStd_Name.hxx>
#include <TCollection_AsciiString.hxx>
#include <TCollection_ExtendedString.hxx>
#include <BRepBuilderAPI_GTransform.hxx>
#include <gp_GTrsf.hxx>
#include <functional>

// vy_occt_import_facets(points, &nums): more of each face of the model's first solid than vy_occt_import_faces
// gives (cad_import._off_axis, _turned_with_features): first the solid's volume and centre of mass (CadQuery's
// Volume() and Center()), then for each face in the same order: 1 when its orientation is reversed; for a cylinder or
// cone 1 when the material lies outside it (its normal at the middle of its parameters facing the axis: _off_axis's
// hollow); its span of U; its area; a cone's reference radius or a torus's minor radius (0 for the others); and,
// when points is 1, its edges (TopExp's map) and 65 points along each (positionAt(j / 64)), else 0 edges. -1
// with no solid.
static inline int64_t vy_occt_import_facets(int64_t points, double** nums, size_t* nnums) {
    int64_t solids = 0;
    TopoDS_Shape s = vy_occt_model_solid(&solids);
    std::vector<double> out;
    if (solids > 0) {
        GProp_GProps g;
        BRepGProp::VolumeProperties(s, g);
        gp_Pnt c = g.CentreOfMass();
        out.push_back(g.Mass()); out.push_back(c.X()); out.push_back(c.Y()); out.push_back(c.Z());
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(s, TopAbs_FACE, faces);
        for (int k = 1; k <= faces.Extent(); ++k) {
            TopoDS_Face f = TopoDS::Face(faces(k));
            BRepAdaptor_Surface* pa = new BRepAdaptor_Surface(f);
            BRepAdaptor_Surface& a = *pa;
            bool rev = f.Orientation() == TopAbs_REVERSED;
            double hollow = 0;
            GeomAbs_SurfaceType t = a.GetType();
            if (t == GeomAbs_Cylinder || t == GeomAbs_Cone) {
                double u = (a.FirstUParameter() + a.LastUParameter()) / 2, v = (a.FirstVParameter() + a.LastVParameter()) / 2;
                gp_Pnt q;
                gp_Vec du, dv;
                a.D1(u, v, q, du, dv);
                gp_Vec n = du.Crossed(dv);
                if (rev) n.Reverse();
                gp_Ax1 ax = t == GeomAbs_Cylinder ? a.Cylinder().Axis() : a.Cone().Axis();
                gp_Pnt o = ax.Location();
                gp_Dir d = ax.Direction();
                double w[3] = {q.X() - o.X(), q.Y() - o.Y(), q.Z() - o.Z()};
                double along = w[0] * d.X() + w[1] * d.Y() + w[2] * d.Z();
                double radial[3] = {w[0] - along * d.X(), w[1] - along * d.Y(), w[2] - along * d.Z()};
                hollow = n.X() * radial[0] + n.Y() * radial[1] + n.Z() * radial[2] < 0 ? 1 : 0;
            }
            GProp_GProps ga;
            BRepGProp::SurfaceProperties(f, ga);
            double third = t == GeomAbs_Torus ? a.Torus().MinorRadius() : t == GeomAbs_Cone ? a.Cone().RefRadius() : 0.0;
            out.push_back(rev ? 1 : 0); out.push_back(hollow); out.push_back(a.LastUParameter() - a.FirstUParameter());
            out.push_back(ga.Mass()); out.push_back(third);
            if (points != 1) { out.push_back(0); continue; }
            TopTools_IndexedMapOfShape edges;
            TopExp::MapShapes(f, TopAbs_EDGE, edges);
            std::vector<double> pts;
            int good = 0;
            for (int e = 1; e <= edges.Extent(); ++e) {
                const TopoDS_Edge& ed = TopoDS::Edge(edges(e));
                if (BRep_Tool::Degenerated(ed)) continue;
                std::vector<double> one;
                try {
                    for (int j = 0; j <= 64; ++j) {
                        gp_Pnt p = vy_occt_position_at(ed, j / 64.0);
                        one.push_back(p.X()); one.push_back(p.Y()); one.push_back(p.Z());
                    }
                } catch (...) { continue; }
                pts.insert(pts.end(), one.begin(), one.end());
                ++good;
            }
            out.push_back(good);
            out.insert(out.end(), pts.begin(), pts.end());
        }
    } else solids = -1;
    *nnums = out.size();
    *nums = (double*)std::malloc(sizeof(double) * (out.size() > 0 ? out.size() : 1));
    for (size_t k = 0; k < out.size(); ++k) (*nums)[k] = out[k];
    return solids;
}

// vy_occt_import_floors(walls, &nums): the faces of the model's first solid (numbered from 1) every edge of which is
// an edge of one of the walls (faces numbered from 1): a pocket's floor its sloped walls enclose (_off_axis). -1
// with no solid.
static inline int64_t vy_occt_import_floors(const double* walls, size_t nwalls, double** nums, size_t* nnums) {
    *nnums = 0;
    int64_t solids = 0;
    TopoDS_Shape s = vy_occt_model_solid(&solids);
    TopTools_IndexedMapOfShape faces;
    if (solids > 0) TopExp::MapShapes(s, TopAbs_FACE, faces);
    *nums = (double*)std::malloc(sizeof(double) * (faces.Extent() + 1));
    if (solids <= 0) return -1;
    TopTools_IndexedMapOfShape keys;
    for (size_t k = 0; k < nwalls; ++k) {
        int i = (int)std::llround(walls[k]);
        if (i >= 1 && i <= faces.Extent()) TopExp::MapShapes(faces(i), TopAbs_EDGE, keys);
    }
    for (int k = 1; k <= faces.Extent(); ++k) {
        TopTools_IndexedMapOfShape edges;
        TopExp::MapShapes(faces(k), TopAbs_EDGE, edges);
        bool all = true;
        for (int e = 1; e <= edges.Extent() && all; ++e) all = keys.Contains(edges(e));
        if (all) (*nums)[(*nnums)++] = k;
    }
    return 0;
}

// vy_occt_import_pieces(a, b, prefix, fuzzy, &nums): what the first solid in BREP file a has that b's has not (a
// boolean cut, treating faces within fuzzy as one when it is above 0: 1e-4 for cad_import._boolean, 0 for CadQuery's
// plain cut), each solid of it written to prefix + its number
// (from 1) + ".brep", and its volume (CadQuery's Volume()). The number of solids, -1 when a file cannot be read or
// the boolean fails.
static inline int64_t vy_occt_import_pieces(const char* pa, const char* pb, const char* prefix, double fuzzy, double** nums, size_t* nnums) {
    *nnums = 0;
    *nums = (double*)std::malloc(sizeof(double));
    TopoDS_Shape sa, sb;
    BRep_Builder builder;
    if (!BRepTools::Read(sa, pa, builder) || !BRepTools::Read(sb, pb, builder)) return -1;
    TopExp_Explorer ea(sa, TopAbs_SOLID), eb(sb, TopAbs_SOLID);
    if (!ea.More() || !eb.More()) return -1;
    TopTools_ListOfShape args, tools;
    args.Append(ea.Current());
    tools.Append(eb.Current());
    BRepAlgoAPI_Cut* op = new BRepAlgoAPI_Cut();
    op->SetArguments(args);
    op->SetTools(tools);
    if (fuzzy > 0) op->SetFuzzyValue(fuzzy);
    op->Build();
    if (!op->IsDone()) return -1;
    TopTools_IndexedMapOfShape got;
    TopExp::MapShapes(op->Shape(), TopAbs_SOLID, got);
    std::free(*nums);
    *nums = (double*)std::malloc(sizeof(double) * (got.Extent() + 1));
    for (int k = 1; k <= got.Extent(); ++k) {
        std::string path = std::string(prefix) + std::to_string(k) + ".brep";
        if (!BRepTools::Write(got(k), path.c_str())) return -1;
        GProp_GProps g;
        BRepGProp::VolumeProperties(got(k), g);
        (*nums)[(*nnums)++] = g.Mass();
    }
    return got.Extent();
}

// vy_occt_import_areas(a, &nums): the area of each face of the model's first solid's section by the level plane
// z = a, in the order vy_occt_import_loops gives them (cad_import._through_tool's fullest section). -1 when the cut
// fails.
static inline int64_t vy_occt_import_areas(double a, double** nums, size_t* nnums) {
    *nnums = 0;
    int64_t solids = 0;
    TopoDS_Shape s = vy_occt_model_solid(&solids);
    std::vector<double> out;
    int64_t made = -1;
    if (solids > 0) {
        TopoDS_Shape cutter = (new BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, a), gp_Dir(0, 0, 1))))->Face();
        BRepAlgoAPI_Common* op = new BRepAlgoAPI_Common(s, cutter);
        if (op->IsDone()) {
            TopTools_IndexedMapOfShape faces;
            TopExp::MapShapes(op->Shape(), TopAbs_FACE, faces);
            made = faces.Extent();
            for (int k = 1; k <= faces.Extent(); ++k) {
                GProp_GProps g;
                BRepGProp::SurfaceProperties(faces(k), g);
                out.push_back(g.Mass());
            }
        }
    }
    *nnums = out.size();
    *nums = (double*)std::malloc(sizeof(double) * (out.size() > 0 ? out.size() : 1));
    for (size_t k = 0; k < out.size(); ++k) (*nums)[k] = out[k];
    return made;
}

// A label's name (TDataStd_Name) in UTF-8, stripped of spaces and line breaks at its ends; "" when it has none.
static inline std::string vy_occt_label_name(const TDF_Label& label) {
    Handle(TDataStd_Name) n;
    if (!label.FindAttribute(TDataStd_Name::GetID(), n) || n.IsNull()) return "";
    const TCollection_ExtendedString& e = n->Get();
    std::vector<char> buf(4 * (size_t)e.Length() + 8, 0);
    char* p = buf.data();
    e.ToUTF8CString(p);
    std::string out(buf.data());
    size_t a = out.find_first_not_of(" \t\r\n\f\v"), b = out.find_last_not_of(" \t\r\n\f\v");
    return a == std::string::npos ? "" : out.substr(a, b - a + 1);
}

// A name written on one line of the manifest: line breaks made spaces.
static inline std::string vy_occt_one_line(std::string s) {
    for (char& c : s) if (c == '\n' || c == '\r') c = ' ';
    return s;
}

// vy_occt_import_assembly(step, prefix): a STEP file's product tree read as cad_assembly.read does, written to
// prefix + "assembly.txt": "proto K NAME" for each distinct part (K from 1; NAME its label's name, or the
// component's, or "", before cad_assembly._part_name), its solid written in its own coordinates to prefix + K +
// ".brep"; "inst K R00 R01 R02 T0 R10 .. T2 NAME" for each placed instance (NAME the component's name, "" for none);
// and "mirror K PATH" when instance K (from 1) is a mirror, its part placed where it lies written to PATH. The
// number of instances, -1 when the file cannot be read, 0 when it holds no solid.
static inline int64_t vy_occt_import_assembly(const char* step, const char* prefix) {
    Handle(TDocStd_Document) doc = new TDocStd_Document(TCollection_ExtendedString("XmlOcaf"));
    STEPCAFControl_Reader* r = new STEPCAFControl_Reader();
    r->SetNameMode(Standard_True);
    if (r->ReadFile(step) != IFSelect_RetDone || !r->Transfer(doc)) return -1;
    Handle(XCAFDoc_ShapeTool) tool = XCAFDoc_DocumentTool::ShapeTool(doc->Main());
    TDF_LabelSequence tops;
    tool->GetFreeShapes(tops);
    struct Leaf { std::string entry; std::vector<int> protos; gp_Trsf own; };
    std::vector<Leaf> seen;
    std::vector<std::string> lines;
    std::vector<TopoDS_Shape> shapes;
    int nprotos = 0, ninst = 0;
    std::string pre(prefix);
    std::function<void(const TDF_Label&, const gp_Trsf&, const std::string&)> walk;
    auto leaf = [&](const TDF_Label& label, const gp_Trsf& trsf, const std::string& name) {
        TCollection_AsciiString es;
        TDF_Tool::Entry(label, es);
        std::string key = es.ToCString();
        int at = -1;
        for (size_t k = 0; k < seen.size(); ++k) if (seen[k].entry == key) at = (int)k;
        if (at < 0) {
            TopoDS_Shape whole = XCAFDoc_ShapeTool::GetShape(label);
            Leaf L;
            L.entry = key;
            L.own = whole.Location().Transformation();
            TopoDS_Shape shape = whole.Located(TopLoc_Location());
            std::string base = vy_occt_label_name(label);
            if (base.empty()) base = name;
            for (TopExp_Explorer ex(shape, TopAbs_SOLID); ex.More(); ex.Next()) {
                ++nprotos;
                std::string path = pre + std::to_string(nprotos) + ".brep";
                BRepTools::Write(ex.Current(), path.c_str());
                shapes.push_back(ex.Current());
                L.protos.push_back(nprotos);
            }
            int count = (int)L.protos.size();
            for (int k = 0; k < count; ++k)
                lines.push_back("proto " + std::to_string(L.protos[k]) + " " + std::to_string(count) + " " + std::to_string(k + 1) + " " + vy_occt_one_line(base));
            seen.push_back(L);
            at = (int)seen.size() - 1;
        }
        gp_Trsf full = trsf.Multiplied(seen[at].own);
        for (int p : seen[at].protos) {
            ++ninst;
            std::ostringstream o;
            o.precision(17);
            o << "inst " << p;
            for (int i = 1; i <= 3; ++i) for (int j = 1; j <= 4; ++j) o << " " << full.Value(i, j);
            o << " " << vy_occt_one_line(name);
            lines.push_back(o.str());
            double det = full.VectorialPart().Determinant();
            if (det < 0) {
                gp_GTrsf gt;
                for (int i = 1; i <= 3; ++i) for (int j = 1; j <= 4; ++j) gt.SetValue(i, j, full.Value(i, j));
                BRepBuilderAPI_GTransform* m = new BRepBuilderAPI_GTransform(shapes[p - 1], gt, Standard_True);
                std::string path = pre + "mirror" + std::to_string(ninst) + ".brep";
                if (m->IsDone()) BRepTools::Write(m->Shape(), path.c_str());
                lines.push_back("mirror " + std::to_string(ninst) + " " + path);
            }
        }
    };
    walk = [&](const TDF_Label& label, const gp_Trsf& trsf, const std::string& name) {
        if (XCAFDoc_ShapeTool::IsAssembly(label)) {
            TDF_LabelSequence comps;
            XCAFDoc_ShapeTool::GetComponents(label, comps, Standard_False);
            for (int i = 1; i <= comps.Length(); ++i) {
                TDF_Label comp = comps.Value(i);
                TDF_Label ref;
                XCAFDoc_ShapeTool::GetReferredShape(comp, ref);
                gp_Trsf t = trsf.Multiplied(XCAFDoc_ShapeTool::GetLocation(comp).Transformation());
                std::string cname = vy_occt_label_name(comp);
                if (cname.empty()) cname = vy_occt_label_name(ref);
                walk(ref, t, cname);
            }
        } else leaf(label, trsf, name);
    };
    for (int i = 1; i <= tops.Length(); ++i) {
        TDF_Label top = tops.Value(i);
        walk(top, gp_Trsf(), XCAFDoc_ShapeTool::IsAssembly(top) ? std::string() : vy_occt_label_name(top));
    }
    std::ofstream f(pre + "assembly.txt", std::ios::binary);
    for (const std::string& l : lines) f << l << "\n";
    f.close();
    return ninst;
}

// vy_occt_import_topo(&nums): how the faces of the model's first solid meet, and their outlines (cad_import._off_axis:
// _sharp_edge_point, its sloped faces' pieces and hollows, _face_prism). For each face in vy_occt_import_faces's
// order: its centre of mass (CadQuery's Face.Center()); its normal at the middle of its parameters (normalAt());
// how many edges it has (TopExp's map, as Edges()) and for each the edge's number in the solid's map of edges (from
// 1, the same for the faces that share it, as hashCode) and 1 when it is a line; then its outer wire walked as
// BRepTools_WireExplorer(wire, face) walks it: how many edges, and for each 1 when it is a line, 1 when it runs
// forward, how many points and the points (positionAt(j / n), n 1 for a line, else 16). -1 with no solid.
static inline int64_t vy_occt_import_topo(double** nums, size_t* nnums) {
    int64_t solids = 0;
    TopoDS_Shape s = vy_occt_model_solid(&solids);
    std::vector<double> out;
    if (solids > 0) {
        TopTools_IndexedMapOfShape faces, all;
        TopExp::MapShapes(s, TopAbs_FACE, faces);
        TopExp::MapShapes(s, TopAbs_EDGE, all);
        for (int k = 1; k <= faces.Extent(); ++k) {
            TopoDS_Face f = TopoDS::Face(faces(k));
            GProp_GProps g;
            BRepGProp::SurfaceProperties(f, g);
            gp_Pnt c = g.CentreOfMass();
            out.push_back(c.X()); out.push_back(c.Y()); out.push_back(c.Z());
            gp_Vec n(0, 0, 0);
            try { n = vy_occt_normal(f); } catch (...) {}
            out.push_back(n.X()); out.push_back(n.Y()); out.push_back(n.Z());
            TopTools_IndexedMapOfShape edges;
            TopExp::MapShapes(f, TopAbs_EDGE, edges);
            out.push_back(edges.Extent());
            for (int e = 1; e <= edges.Extent(); ++e) {
                out.push_back(all.FindIndex(edges(e)));
                out.push_back((new BRepAdaptor_Curve(TopoDS::Edge(edges(e))))->GetType() == GeomAbs_Line ? 1 : 0);
            }
            std::vector<double> wire;
            int nw = 0;
            try {
                TopoDS_Wire w = BRepTools::OuterWire(f);
                if (!w.IsNull()) {
                    for (BRepTools_WireExplorer* ex = new BRepTools_WireExplorer(w, f); ex->More(); ex->Next()) {
                        const TopoDS_Edge& ed = ex->Current();
                        bool line = (new BRepAdaptor_Curve(ed))->GetType() == GeomAbs_Line;
                        int m = line ? 1 : 16;
                        wire.push_back(line ? 1 : 0);
                        wire.push_back(ex->Orientation() == TopAbs_FORWARD ? 1 : 0);
                        wire.push_back(m + 1);
                        for (int j = 0; j <= m; ++j) {
                            gp_Pnt p = vy_occt_position_at(ed, (double)j / (double)m);
                            wire.push_back(p.X()); wire.push_back(p.Y()); wire.push_back(p.Z());
                        }
                        ++nw;
                    }
                }
            } catch (...) { wire.clear(); nw = 0; }
            out.push_back(nw);
            out.insert(out.end(), wire.begin(), wire.end());
        }
    } else solids = -1;
    *nnums = out.size();
    *nums = (double*)std::malloc(sizeof(double) * (out.size() > 0 ? out.size() : 1));
    for (size_t k = 0; k < out.size(); ++k) (*nums)[k] = out[k];
    return solids;
}

// vy_occt_chamfer(solid, d1, d2, angle, wx, wy, wz, points, &tags): see the top of this header
#include <BRepFilletAPI_MakeChamfer.hxx>
static inline int64_t vy_occt_chamfer(const double* solid, size_t nsolid, double d1, double d2, double angle, double wx, double wy,
                                      double wz, const double* points, size_t npoints, int64_t** tags, size_t* ntags) {
    *ntags = 0;
    *tags = (int64_t*)std::malloc(sizeof(int64_t));
    if (nsolid < 4 || npoints < 3) return -1;
    int ierr = 0;
    std::string file = vy_occt_scratch("chamfer");
    gmshWrite(file.c_str(), &ierr);
    TopoDS_Shape model;
    BRep_Builder builder;
    bool read = ierr == 0 && BRepTools::Read(model, file.c_str(), builder);
    std::remove(file.c_str());
    if (!read) return -1;
    TopoDS_Shape s = vy_occt_matching(model, solid);
    if (s.IsNull()) return -1;
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(s, TopAbs_EDGE, edges);
    TopTools_IndexedDataMapOfShapeListOfShape faces_of;
    TopExp::MapShapesAndAncestors(s, TopAbs_EDGE, TopAbs_FACE, faces_of);
    TopoDS_Shape out;
    try {
        BRepFilletAPI_MakeChamfer* mk = new BRepFilletAPI_MakeChamfer(s);
        for (size_t k = 0; k + 2 < npoints; k += 3) {
            // the solid's edge through the point
            TopoDS_Vertex at = (new BRepBuilderAPI_MakeVertex(gp_Pnt(points[k], points[k + 1], points[k + 2])))->Vertex();
            int found = 0;
            double nearest = 1e-4;
            for (int i = 1; i <= edges.Extent(); ++i) {
                BRepExtrema_DistShapeShape* d = new BRepExtrema_DistShapeShape(at, edges(i));
                if (d->IsDone() && d->Value() < nearest) { nearest = d->Value(); found = i; }
            }
            if (found == 0) return -1;
            TopoDS_Edge e = TopoDS::Edge(edges(found));
            // the face of the edge whose outward normal at the edge's middle (by length) is nearest the direction
            BRepAdaptor_Curve* c = new BRepAdaptor_Curve(e);
            gp_Pnt mid = vy_occt_at(c, GCPnts_AbscissaPoint::Length(*c), 0.5);
            TopoDS_Face best;
            double score = -2.0;
            for (TopTools_ListIteratorOfListOfShape it(faces_of.FindFromKey(e)); it.More(); it.Next()) {
                TopoDS_Face f = TopoDS::Face(it.Value());
                Handle(Geom_Surface) surf = BRep_Tool::Surface(f);
                GeomAPI_ProjectPointOnSurf* proj = new GeomAPI_ProjectPointOnSurf(mid, surf);
                if (!proj->IsDone() || proj->NbPoints() < 1) continue;
                double u = 0, v = 0;
                proj->LowerDistanceParameters(u, v);
                gp_Pnt p;
                gp_Vec du, dv;
                surf->D1(u, v, p, du, dv);
                gp_Vec n = du.Crossed(dv);
                if (f.Orientation() == TopAbs_REVERSED) n.Reverse();
                if (n.Magnitude() <= 0) continue;
                n.Normalize();
                double sc = n.X() * wx + n.Y() * wy + n.Z() * wz;
                if (sc > score + 1e-9) { best = f; score = sc; }
            }
            if (best.IsNull()) return -1;
            if (d2 > 0) mk->Add(d1, d2, e, best);
            else mk->AddDA(d1, angle, e, best);
        }
        mk->Build();
        if (!mk->IsDone()) return -2;
        out = mk->Shape();
    } catch (...) {
        return -2;
    }
    if (out.IsNull() || !vy_occt_valid(out)) return -2;
    int* dim_tags = nullptr;
    size_t n = 0;
    vy_occt_import(out, &dim_tags, &n, &ierr);
    std::vector<int64_t> solids;
    for (size_t k = 0; k + 1 < n; k += 2)
        if (dim_tags[k] == 3) solids.push_back(dim_tags[k + 1]);
    if (dim_tags != nullptr) gmshFree(dim_tags);
    if (ierr != 0 || solids.empty()) return -1;
    std::free(*tags);
    *tags = (int64_t*)std::malloc(solids.size() * sizeof(int64_t));
    for (size_t k = 0; k < solids.size(); ++k) (*tags)[k] = solids[k];
    *ntags = solids.size();
    return (int64_t)solids.size();
}

/* The Onshape feature translator in the native compiler (osfeatures.dp, onshape_features.py, item 191i): what a
   feature asks of the part so far, the parts written as BREP files (one a line in `paths`). */

static inline std::vector<TopoDS_Shape> vy_os_shapes(const char* paths) {
    std::vector<TopoDS_Shape> out;
    std::string all(paths ? paths : "");
    size_t at = 0;
    while (at <= all.size()) {
        size_t end = all.find('\n', at);
        if (end == std::string::npos) end = all.size();
        std::string path = all.substr(at, end - at);
        if (!path.empty()) {
            TopoDS_Shape shape;
            BRep_Builder builder;
            if (!BRepTools::Read(shape, path.c_str(), builder)) return std::vector<TopoDS_Shape>();
            out.push_back(shape);
        }
        at = end + 1;
    }
    return out;
}

// A point a fraction s of an edge's length from its first parameter (CadQuery's positionAt(s)).
static inline gp_Pnt vy_os_at(const TopoDS_Edge& e, double s) {
    BRepAdaptor_Curve* c = new BRepAdaptor_Curve(e);
    double len = GCPnts_AbscissaPoint::Length(*c);
    GCPnts_AbscissaPoint* ap = new GCPnts_AbscissaPoint(*c, len * s, c->FirstParameter());
    return c->Value(ap->IsDone() ? ap->Parameter() : c->FirstParameter() + s * (c->LastParameter() - c->FirstParameter()));
}

// The point a feature names an edge by, which does not depend on where the kernel starts the edge: the middle of
// its length, or on a whole circle the point straight out from the centre along X (along Y when X is its axis).
static inline gp_Pnt vy_os_edge_point(const TopoDS_Edge& e) {
    BRepAdaptor_Curve* c = new BRepAdaptor_Curve(e);
    gp_Pnt a = c->Value(c->FirstParameter()), b = c->Value(c->LastParameter());
    if (c->GetType() == GeomAbs_Circle && a.Distance(b) < 1e-7) {
        gp_Circ ci = c->Circle();
        gp_Dir n = ci.Axis().Direction();
        double d[3] = {1.0, 0.0, 0.0};
        if (std::fabs(n.X()) > 1 - 1e-9) { d[0] = 0.0; d[1] = 1.0; }
        double dn = d[0] * n.X() + d[1] * n.Y() + d[2] * n.Z();
        double v[3] = {d[0] - dn * n.X(), d[1] - dn * n.Y(), d[2] - dn * n.Z()};
        double m = std::sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
        gp_Pnt o = ci.Location();
        double r = ci.Radius();
        return gp_Pnt(o.X() + r * v[0] / m, o.Y() + r * v[1] / m, o.Z() + r * v[2] / m);
    }
    return vy_os_at(e, 0.5);
}

static inline bool vy_os_before(const gp_Pnt& p, const gp_Pnt& q) {
    long long a[3] = {std::llround(p.X() * 1e6), std::llround(p.Y() * 1e6), std::llround(p.Z() * 1e6)};
    long long b[3] = {std::llround(q.X() * 1e6), std::llround(q.Y() * 1e6), std::llround(q.Z() * 1e6)};
    return a[0] != b[0] ? a[0] < b[0] : a[1] != b[1] ? a[1] < b[1] : a[2] < b[2];
}

// A face's normal at the middle of its parameters, turned with the face (CadQuery's normalAt()).
static inline gp_Vec vy_os_normal(const TopoDS_Face& f) {
    double u0, u1, v0, v1;
    BRepTools::UVBounds(f, u0, u1, v0, v1);
    Handle(Geom_Surface) surface = BRep_Tool::Surface(f);
    if (surface.IsNull()) return gp_Vec(0, 0, 0);
    gp_Pnt p;
    gp_Vec du, dv;
    surface->D1(0.5 * (u0 + u1), 0.5 * (v0 + v1), p, du, dv);
    gp_Vec nv = du.Crossed(dv);
    if (f.Orientation() == TopAbs_REVERSED) nv.Reverse();
    if (nv.Magnitude() > 0) nv.Normalize();
    return nv;
}

static inline gp_Pnt vy_os_centre(const TopoDS_Shape& f) {
    GProp_GProps props;
    BRepGProp::SurfaceProperties(f, props);
    return props.CentreOfMass();
}

static inline double vy_os_distance(const TopoDS_Shape& a, const TopoDS_Shape& b) {
    BRepExtrema_DistShapeShape* d = new BRepExtrema_DistShapeShape();
    d->LoadS1(a);
    d->LoadS2(b);
    d->Perform();
    return d->IsDone() ? d->Value() : 1e300;
}

static inline double vy_os_c(const gp_Pnt& p, int k) { return k == 0 ? p.X() : k == 1 ? p.Y() : p.Z(); }

// The edges `sel` names on a part (std_cad._select_edges): their indexes in the part's map of edges.
static inline std::vector<int> vy_os_selected(const TopTools_IndexedMapOfShape& em, const double* box, int sel) {
    std::vector<int> out;
    for (int k = 1; k <= em.Extent(); ++k) {
        const TopoDS_Edge& e = TopoDS::Edge(em(k));
        BRepAdaptor_Curve* c = new BRepAdaptor_Curve(e);
        gp_Pnt pts[3] = {c->Value(c->FirstParameter()), c->Value(c->LastParameter()), vy_os_at(e, 0.5)};
        bool line = c->GetType() == GeomAbs_Line, circle = c->GetType() == GeomAbs_Circle;
        bool take = false;
        if (sel <= 5) {  // top, bottom, +x, -x, +y, -y
            int axis = sel <= 1 ? 2 : (sel - 2) / 2;
            bool high = sel == 0 || (sel >= 2 && sel % 2 == 0);
            double lim = high ? box[3 + axis] : box[axis];
            take = true;
            for (const gp_Pnt& p : pts) if (!(std::fabs(vy_os_c(p, axis) - lim) < 1e-6)) take = false;
        } else if (sel <= 8) {  // vertical, |x, |y
            int axis = sel == 6 ? 2 : sel - 7;
            double d[3] = {pts[1].X() - pts[0].X(), pts[1].Y() - pts[0].Y(), pts[1].Z() - pts[0].Z()};
            take = line && std::fabs(d[axis]) > 1e-6;
            for (int i = 0; i < 3; ++i) if (i != axis && !(std::fabs(d[i]) < 1e-6)) take = false;
        } else if (sel == 9) {
            take = circle;
        } else {
            take = true;
        }
        if (take) out.push_back(k);
    }
    return out;
}

// A vertex at p (made by BRep_Builder: the MakeShape classes' vtables are not in Gmsh's library).
static inline TopoDS_Shape vy_os_vertex(const gp_Pnt& p) {
    BRep_Builder b;
    TopoDS_Vertex v;
    b.MakeVertex(v, p, 1e-7);
    return v;
}

// vy_occt_os_geo(kind, nums, paths, &out): 1 touch: whether the first part meets each other one (1 or 0); 2 box:
// the first part's box as CadQuery's BoundingBox gives it; 3 rays (DX DY DZ, then points): for each point whether
// the line from it along the direction meets a face, and the first such distance; 4, 5, 6 cap (K LEVEL N, then N
// points): how many flat faces square to axis K lie at LEVEL with every point on them, and the first one's normal
// along K, then for 5 its edges (how many, then a point on each, sorted) and for 6 whether it is the part's outermost
// face that way (as CadQuery's faces(">Z") picks); 7 edges: how many, then for each (sorted by its point) its points
// at 0.15, 0.5 and 0.85 of its length and its point; 8 edge points (N, then for each curve its count and points):
// 1 and a point on each edge some curve lies along with the named edge set that is exactly those (-1 for none), or 0
// when a curve lies along no edge; 9 a cap face (as 4) and its wires, the outer first: each a circle (-1, centre,
// radius) or its edges in order (how many, then for each 1 line, 2 arc or 0 other, its start, end and middle). Its
// value is 0, or -1 when a file cannot be read.
static inline int64_t vy_occt_os_geo(int64_t kind, const double* in, size_t nin, const char* paths, double** nums, size_t* nnums) {
    *nnums = 0;
    *nums = (double*)std::malloc(sizeof(double));
    std::vector<TopoDS_Shape> shapes = vy_os_shapes(paths);
    if (shapes.empty()) return -1;
    const TopoDS_Shape& s = shapes[0];
    std::vector<double> out;
    if (kind == 1) {
        for (size_t k = 1; k < shapes.size(); ++k) out.push_back(vy_os_distance(s, shapes[k]) <= 1e-6 ? 1.0 : 0.0);
    } else if (kind == 2) {
        Bnd_Box box;
        BRepBndLib::AddOptimal(s, box, Standard_True, Standard_False);
        double b[6];
        box.Get(b[0], b[1], b[2], b[3], b[4], b[5]);
        out.insert(out.end(), b, b + 6);
    } else if (kind == 3) {
        std::vector<IntCurvesFace_Intersector*> faces;
        TopTools_IndexedMapOfShape fs;
        TopExp::MapShapes(s, TopAbs_FACE, fs);
        for (int k = 1; k <= fs.Extent(); ++k) faces.push_back(new IntCurvesFace_Intersector(TopoDS::Face(fs(k)), 1e-7, Standard_True, Standard_True));
        gp_Dir d(in[0], in[1], in[2]);
        for (size_t k = 3; k + 2 < nin; k += 3) {
            gp_Lin l(gp_Pnt(in[k], in[k + 1], in[k + 2]), d);
            double best = 0.0;
            bool found = false;
            for (IntCurvesFace_Intersector* f : faces) {
                f->Perform(l, 1e-6, 1e9);
                if (!f->IsDone()) continue;
                for (int i = 1; i <= f->NbPnt(); ++i) {
                    double w = f->WParameter(i);
                    if (!found || w < best) { best = w; found = true; }
                }
            }
            out.push_back(found ? 1.0 : 0.0);
            out.push_back(best);
        }
    } else if ((kind >= 4 && kind <= 6 || kind == 9) && nin >= 3) {
        int axis = (int)std::llround(in[0]);
        double level = in[1];
        size_t np = (size_t)std::llround(in[2]);
        std::vector<TopoDS_Shape> points;
        for (size_t k = 0; k < np && 5 + 3 * k < nin; ++k) points.push_back(vy_os_vertex(gp_Pnt(in[3 + 3 * k], in[4 + 3 * k], in[5 + 3 * k])));
        TopTools_IndexedMapOfShape fs;
        TopExp::MapShapes(s, TopAbs_FACE, fs);
        std::vector<int> found;
        std::vector<double> sign;
        std::vector<std::array<double, 3>> most;  // (points on it, its index, its sign) for each face at the level
        for (int k = 1; k <= fs.Extent(); ++k) {
            const TopoDS_Face& f = TopoDS::Face(fs(k));
            if ((new BRepAdaptor_Surface(f))->GetType() != GeomAbs_Plane) continue;
            gp_Vec n = vy_os_normal(f);
            double nk = axis == 0 ? n.X() : axis == 1 ? n.Y() : n.Z();
            if (std::fabs(std::fabs(nk) - 1) > 1e-9) continue;
            if (std::fabs(vy_os_c(vy_os_centre(f), axis) - level) > 1e-6) continue;
            size_t on = 0;
            for (const TopoDS_Shape& v : points) if (vy_os_distance(f, v) < 1e-4) ++on;
            if (on == points.size()) { found.push_back(k); sign.push_back(nk > 0 ? 1.0 : -1.0); }
            most.push_back({(double)on, (double)k, nk > 0 ? 1.0 : -1.0});
        }
        if (found.empty() && !most.empty()) {
            // a later fillet or chamfer took the cap's edges back: the face that keeps most of its curves' points,
            // when one face keeps more than half of them and the others keep fewer
            std::stable_sort(most.begin(), most.end(), [](const std::array<double, 3>& a, const std::array<double, 3>& b) { return a[0] > b[0]; });
            if (2 * most[0][0] > (double)points.size() && (most.size() == 1 || most[1][0] < most[0][0])) {
                found.push_back((int)most[0][1]);
                sign.push_back(most[0][2]);
            }
        }
        out.push_back((double)found.size());
        out.push_back(found.empty() ? 1.0 : sign[0]);
        if (kind == 5) {
            std::vector<gp_Pnt> pts;
            if (!found.empty()) {
                TopTools_IndexedMapOfShape em;
                TopExp::MapShapes(fs(found[0]), TopAbs_EDGE, em);
                for (int k = 1; k <= em.Extent(); ++k) pts.push_back(vy_os_edge_point(TopoDS::Edge(em(k))));
            }
            std::stable_sort(pts.begin(), pts.end(), vy_os_before);
            out.push_back((double)pts.size());
            for (const gp_Pnt& p : pts) { out.push_back(p.X()); out.push_back(p.Y()); out.push_back(p.Z()); }
        }
        if (kind == 9) {  // the face's wires, its outer one first (cad_import._loop)
            std::vector<TopoDS_Wire> wires;
            if (!found.empty()) {
                const TopoDS_Face& f = TopoDS::Face(fs(found[0]));
                TopoDS_Wire outer = BRepTools::OuterWire(f);
                wires.push_back(outer);
                TopTools_IndexedMapOfShape ws;
                TopExp::MapShapes(f, TopAbs_WIRE, ws);
                for (int k = 1; k <= ws.Extent(); ++k) if (!ws(k).IsSame(outer)) wires.push_back(TopoDS::Wire(ws(k)));
            }
            out.push_back((double)wires.size());
            for (const TopoDS_Wire& w : wires) {
                std::vector<std::pair<TopoDS_Edge, bool>> edges;
                for (BRepTools_WireExplorer* ex = new BRepTools_WireExplorer(w); ex->More(); ex->Next()) edges.push_back({ex->Current(), ex->Orientation() == TopAbs_REVERSED});
                if (edges.size() == 1) {
                    BRepAdaptor_Curve* c = new BRepAdaptor_Curve(edges[0].first);
                    if (c->GetType() == GeomAbs_Circle && std::fabs(c->LastParameter() - c->FirstParameter() - 2 * M_PI) < 1e-9) {
                        gp_Circ ci = c->Circle();
                        out.push_back(-1.0);
                        out.push_back(ci.Location().X()); out.push_back(ci.Location().Y()); out.push_back(ci.Location().Z());
                        out.push_back(ci.Radius());
                        continue;
                    }
                }
                out.push_back((double)edges.size());
                for (const auto& er : edges) {
                    BRepAdaptor_Curve* c = new BRepAdaptor_Curve(er.first);
                    double a = c->FirstParameter(), b = c->LastParameter();
                    gp_Pnt p0 = c->Value(er.second ? b : a), p1 = c->Value(er.second ? a : b), m = c->Value((a + b) / 2);
                    out.push_back(c->GetType() == GeomAbs_Line ? 1.0 : c->GetType() == GeomAbs_Circle ? 2.0 : 0.0);
                    for (const gp_Pnt& q : {p0, p1, m}) { out.push_back(q.X()); out.push_back(q.Y()); out.push_back(q.Z()); }
                }
            }
        }
        if (kind == 6) {
            bool top = !found.empty() && sign[0] > 0;
            std::vector<std::pair<double, int>> keyed;
            for (int k = 1; k <= fs.Extent(); ++k) keyed.push_back({vy_os_c(vy_os_centre(fs(k)), axis), k});
            std::stable_sort(keyed.begin(), keyed.end(), [](const std::pair<double, int>& a, const std::pair<double, int>& b) { return a.first < b.first; });
            std::vector<std::vector<int>> clusters;
            double start = 0.0;
            for (size_t i = 0; i < keyed.size(); ++i) {
                if (i == 0 || std::fabs(keyed[i].first - start) > 1e-4) { clusters.push_back({}); start = keyed[i].first; }
                clusters.back().push_back(keyed[i].second);
            }
            bool outermost = false;
            if (!found.empty() && !clusters.empty()) {
                const std::vector<int>& c = top ? clusters.back() : clusters.front();
                outermost = c.size() == 1 && fs(c[0]).IsSame(fs(found[0]));
            }
            out.push_back(outermost ? 1.0 : 0.0);
        }
    } else if (kind == 7) {
        TopTools_IndexedMapOfShape em;
        TopExp::MapShapes(s, TopAbs_EDGE, em);
        std::vector<std::pair<gp_Pnt, int>> order;
        for (int k = 1; k <= em.Extent(); ++k) order.push_back({vy_os_edge_point(TopoDS::Edge(em(k))), k});
        std::stable_sort(order.begin(), order.end(), [](const std::pair<gp_Pnt, int>& a, const std::pair<gp_Pnt, int>& b) { return vy_os_before(a.first, b.first); });
        out.push_back((double)order.size());
        for (const auto& o : order) {
            const TopoDS_Edge& e = TopoDS::Edge(em(o.second));
            gp_Pnt ps[4] = {vy_os_at(e, 0.15), vy_os_at(e, 0.5), vy_os_at(e, 0.85), o.first};
            for (const gp_Pnt& p : ps) { out.push_back(p.X()); out.push_back(p.Y()); out.push_back(p.Z()); }
        }
    } else if (kind == 8 && nin >= 1) {
        TopTools_IndexedMapOfShape em;
        TopExp::MapShapes(s, TopAbs_EDGE, em);
        size_t at = 1, ncurves = (size_t)std::llround(in[0]);
        std::vector<int> chosen;
        std::vector<double> pts;
        bool ok = true;
        for (size_t c = 0; c < ncurves && ok && at < nin; ++c) {
            size_t n = (size_t)std::llround(in[at++]);
            bool hit = false;
            for (size_t j = 0; j < n && at + 2 < nin; ++j, at += 3) {
                TopoDS_Shape v = vy_os_vertex(gp_Pnt(in[at], in[at + 1], in[at + 2]));
                std::vector<int> on;
                for (int k = 1; k <= em.Extent(); ++k) if (vy_os_distance(em(k), v) < 1e-4) on.push_back(k);
                if (on.size() != 1) continue;
                hit = true;
                if (std::find(chosen.begin(), chosen.end(), on[0]) == chosen.end()) {
                    chosen.push_back(on[0]);
                    pts.push_back(in[at]); pts.push_back(in[at + 1]); pts.push_back(in[at + 2]);
                }
            }
            if (!hit) ok = false;
        }
        if (!ok) out.push_back(0.0);
        else {
            out.push_back(1.0);
            out.push_back((double)chosen.size());
            out.insert(out.end(), pts.begin(), pts.end());
            Bnd_Box box;
            BRepBndLib::AddOptimal(s, box, Standard_False, Standard_False);
            double b[6];
            box.Get(b[0], b[1], b[2], b[3], b[4], b[5]);
            int named = -1;
            std::vector<int> sorted_chosen(chosen);
            std::sort(sorted_chosen.begin(), sorted_chosen.end());
            for (int sel = 0; sel <= 10 && named < 0; ++sel) {
                std::vector<int> got = vy_os_selected(em, b, sel);
                if (!got.empty() && got == sorted_chosen) named = sel;
            }
            out.push_back((double)named);
        }
    }
    std::free(*nums);
    *nums = (double*)std::malloc((out.empty() ? 1 : out.size()) * sizeof(double));
    for (size_t k = 0; k < out.size(); ++k) (*nums)[k] = out[k];
    *nnums = out.size();
    return 0;
}

// vy_occt_wall(h, n, start, left, right): cad.extrude(path, height:, left:, right:) as cad_shapes.thin_wall makes it:
// the path's edges (section 1, kept with vy_occt_keep) swept up the plane's normal n by h into a surface, the surface
// moved `right` towards the path's right (seen from the side n points to) and thickened by left + right towards its
// left, its faces offset exactly. The path's direction is read at its start. The value is the solid's tag, -1 when
// the offset fails, -2 when it does not give one valid solid, -3 when the path cannot be read.
static inline int64_t vy_occt_wall(double h, double nx, double ny, double nz, double sx, double sy, double sz, double left, double right) {
    TopoDS_Shape read;
    {
        std::string path = vy_occt_scratch("section1");
        BRep_Builder builder;
        bool ok = BRepTools::Read(read, path.c_str(), builder);
        std::remove(path.c_str());
        if (!ok) return -3;
    }
    TopoDS_Wire wire;
    try {
        BRepBuilderAPI_MakeWire* mk = new BRepBuilderAPI_MakeWire();
        for (TopExp_Explorer ex(read, TopAbs_EDGE); ex.More(); ex.Next()) mk->Add(TopoDS::Edge(ex.Current()));
        if (!mk->IsDone()) return -3;
        wire = mk->Wire();
    } catch (...) {
        return -3;
    }
    gp_Vec n(nx, ny, nz);
    gp_Pnt start(sx, sy, sz);
    // the path's direction at its start: along the edge that starts there, away from it
    gp_Vec tangent;
    gp_Pnt at;
    bool found = false;
    for (TopExp_Explorer ex(wire, TopAbs_EDGE); ex.More() && !found; ex.Next()) {
        BRepAdaptor_Curve* c = new BRepAdaptor_Curve(TopoDS::Edge(ex.Current()));
        double u0 = c->FirstParameter(), u1 = c->LastParameter();
        gp_Pnt p;
        gp_Vec d;
        if (c->Value(u0).Distance(start) < 1e-6) { c->D1(u0, p, d); tangent = d; at = p; found = true; }
        else if (c->Value(u1).Distance(start) < 1e-6) { c->D1(u1, p, d); tangent = -d; at = p; found = true; }
    }
    if (!found || tangent.Magnitude() == 0) return -3;
    tangent.Normalize();
    TopoDS_Shape sheet;
    double sign = 1.0;
    try {
        sheet = (new BRepPrimAPI_MakePrism(wire, gp_Vec(n.X() * h, n.Y() * h, n.Z() * h), Standard_False, Standard_True))->Shape();
        gp_Pnt probe = at.Translated(n * (h / 2));
        TopoDS_Shape v = vy_os_vertex(probe);
        TopoDS_Face face;
        double best = 0;
        for (TopExp_Explorer ex(sheet, TopAbs_FACE); ex.More(); ex.Next()) {
            double d = vy_os_distance(ex.Current(), v);
            if (face.IsNull() || d < best) { face = TopoDS::Face(ex.Current()); best = d; }
        }
        if (face.IsNull()) return -1;
        Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
        GeomAPI_ProjectPointOnSurf* proj = new GeomAPI_ProjectPointOnSurf(probe, surface);
        double u, w;
        proj->LowerDistanceParameters(u, w);
        gp_Pnt p;
        gp_Vec du, dv;
        (new BRepAdaptor_Surface(face))->D1(u, w, p, du, dv);
        gp_Vec fn = du.Crossed(dv);
        if (face.Orientation() == TopAbs_REVERSED) fn.Reverse();
        // +1 when the surface's faces face the path's left (n x the path's direction), else -1
        sign = fn.Dot(n.Crossed(tangent)) > 0 ? 1.0 : -1.0;
        if (right > 0) {
            BRepOffsetAPI_MakeOffsetShape* moved = new BRepOffsetAPI_MakeOffsetShape();
            moved->PerformByJoin(sheet, -sign * right, 1.0e-7, BRepOffset_Skin, Standard_False, Standard_False, GeomAbs_Intersection);
            if (!moved->IsDone()) return -1;
            sheet = moved->Shape();
        }
        BRepOffset_MakeOffset* mk = new BRepOffset_MakeOffset();
        mk->Initialize(sheet, sign * (left + right), 1.0e-7, BRepOffset_Skin, Standard_False, Standard_False, GeomAbs_Intersection, Standard_True);
        mk->MakeOffsetShape();
        if (!mk->IsDone()) return -1;
        sheet = mk->Shape();
    } catch (...) {
        return -1;
    }
    std::vector<TopoDS_Shape> solids;
    for (TopExp_Explorer ex(sheet, TopAbs_SOLID); ex.More(); ex.Next()) solids.push_back(ex.Current());
    if (solids.size() != 1 || !vy_occt_valid(solids[0]) || vy_occt_volume(solids[0], nullptr) <= 0) return -2;
    int ierr = 0;
    int* dim_tags = nullptr;
    size_t nt = 0;
    vy_occt_import(solids[0], &dim_tags, &nt, &ierr);
    int64_t tag = -1;
    for (size_t k = 0; k + 1 < nt; k += 2)
        if (dim_tags[k] == 3 && tag < 0) tag = dim_tags[k + 1];
    if (dim_tags != nullptr) gmshFree(dim_tags);
    return ierr == 0 ? tag : -1;
}

}  // extern "C++"
