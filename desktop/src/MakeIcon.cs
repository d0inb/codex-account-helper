using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Collections.Generic;

class MakeIcon {
    // The same stacked layers used by the local dashboard, at native shell sizes.
    static byte[] LayerBadge(int size) {
        using (var bitmap = new Bitmap(size, size, PixelFormat.Format32bppArgb))
        using (var g = Graphics.FromImage(bitmap))
        using (var path = new GraphicsPath())
        using (var blue = new LinearGradientBrush(new Rectangle(0,0,256,256),Color.FromArgb(30,115,255),Color.FromArgb(4,55,210),65f))
        using (var pen = new Pen(Color.White, size <= 24 ? 17 : 14))
        using (var stream = new MemoryStream()) {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.Clear(Color.Transparent);
            g.ScaleTransform(size/256f, size/256f);
            path.AddArc(6,6,112,112,180,90); path.AddArc(138,6,112,112,270,90);
            path.AddArc(138,138,112,112,0,90); path.AddArc(6,138,112,112,90,90);
            path.CloseFigure(); g.FillPath(blue,path);
            pen.LineJoin = LineJoin.Round; pen.StartCap = pen.EndCap = LineCap.Round;
            g.DrawPolygon(pen, new[] { new Point(128,50),new Point(211,91),new Point(128,132),new Point(45,91) });
            for(int y = 128; y<=165; y+=37)
                g.DrawLines(pen, new[]{new Point(45,y),new Point(128,y+41),new Point(211,y)});
            bitmap.Save(stream,ImageFormat.Png);
            return stream.ToArray();
        }
    }
    static void Main(string[] args) {
        var sizes=new [] {16,20,24,32,40,48,64,96,128,256};
        var images=new List<byte[]>();
        using (var w=new BinaryWriter(File.Create(args[0]))) {
            w.Write((ushort)0); w.Write((ushort)1); w.Write((ushort)sizes.Length);
            int pos = 6 + 16*sizes.Length;
            foreach (var size in sizes) {
                var img=LayerBadge(size); images.Add(img);
                w.Write((byte)size); w.Write((byte)size); w.Write((ushort)0);
                w.Write((ushort)1); w.Write((ushort)32); w.Write(img.Length); w.Write(pos);
                pos+=img.Length;
            }
            foreach (var img in images) w.Write(img);
        }
    }
}
