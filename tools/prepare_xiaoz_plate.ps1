#requires -Version 7.0
<#
.SYNOPSIS
Extract the original front-facing XiaoZ plate from the 4608 x 3072 three-view sheet.
.DESCRIPTION
Uses only the reference's visible pixels. A tight flood of the off-white matte
removes the surrounding canvas and its holes without replacing the artwork.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string] $Source,
    [Parameter(Mandatory)][string] $Output
)

$ErrorActionPreference = 'Stop'
$sourcePath = (Get-Item -LiteralPath $Source).FullName
$destination = [IO.Path]::GetFullPath($Output)
if (Test-Path -LiteralPath $destination) { throw 'Choose a new output path.' }

Add-Type -TypeDefinition @'
public static class XiaozMatte
{
    public static void Remove(byte[] pixels, int width, int height, int stride)
    {
        int length = width * height;
        var matte = new byte[length];
        var queue = new int[length];
        for (int y = 0; y < height; y++)
        for (int x = 0; x < width; x++)
        {
            int i = y * stride + x * 4;
            byte b = pixels[i], g = pixels[i + 1], r = pixels[i + 2];
            // The reference paper is (255,255,254); costume whites are warm/cool shades.
            if (r >= 251 && g >= 251 && b >= 250 &&
                System.Math.Abs(r - g) <= 1 && System.Math.Abs(g - b) <= 2)
                matte[y * width + x] = 1;
        }
        for (int start = 0; start < length; start++)
        {
            if (matte[start] != 1) continue;
            int next = 0, count = 0, flat = 0, hairGap = 0;
            bool outside = false, atCropHem = false;
            Push(start, matte, queue, ref count);
            while (next < count)
            {
                int current = queue[next++];
                int x = current % width, y = current / width;
                int index = y * stride + x * 4;
                if (pixels[index] == 254 && pixels[index + 1] == 255 && pixels[index + 2] == 255)
                    flat++;
                // Some openings in the outer strands have a slightly different
                // matte than the canvas. Never apply this rule to the skirt or face.
                if (y >= 280 && y < 1550 && (x < 570 || x > 1090) &&
                    pixels[index] == 254 && pixels[index + 1] == 254 && pixels[index + 2] == 254)
                    hairGap++;
                // The bottom is a cut through her skirt, not exterior paper.
                outside |= x == 0 || x == width - 1 || y == 0;
                atCropHem |= y == height - 1;
                if (x > 0) Push(current - 1, matte, queue, ref count);
                if (x + 1 < width) Push(current + 1, matte, queue, ref count);
                if (y > 0) Push(current - width, matte, queue, ref count);
                if (y + 1 < height) Push(current + width, matte, queue, ref count);
            }
            // Enclosed holes between hair/arms and clothes contain the same flat paper color.
            if (!outside && (atCropHem || count < 9 ||
                (flat * 2 < count && hairGap * 4 < count * 3))) continue;
            for (int n = 0; n < count; n++)
            {
                int current = queue[n];
                int offset = current / width * stride + current % width * 4;
                pixels[offset + 3] = 0;
            }
        }
    }

    private static void Push(int index, byte[] matte, int[] queue, ref int count)
    {
        if (matte[index] != 1) return;
        matte[index] = 2;
        queue[count++] = index;
    }
}
'@

$sourceBitmap = [Drawing.Bitmap]::new($sourcePath)
try {
    if ($sourceBitmap.Width -ne 4608 -or $sourceBitmap.Height -ne 3072) {
        throw 'Use the original 4608 × 3072 XiaoZ three-view sheet.'
    }
    $rect = [Drawing.Rectangle]::new(0, 63, 1596, 2128)
    $format = [Drawing.Imaging.PixelFormat]::Format32bppArgb
    $plate = $sourceBitmap.Clone($rect, $format)
    try {
        $bits = $plate.LockBits([Drawing.Rectangle]::new(0, 0, $plate.Width, $plate.Height),
            [Drawing.Imaging.ImageLockMode]::ReadWrite, $format)
        try {
            $pixels = [byte[]]::new($bits.Stride * $bits.Height)
            [Runtime.InteropServices.Marshal]::Copy($bits.Scan0, $pixels, 0, $pixels.Length)
            [XiaozMatte]::Remove($pixels, $bits.Width, $bits.Height, $bits.Stride)
            [Runtime.InteropServices.Marshal]::Copy($pixels, 0, $bits.Scan0, $pixels.Length)
        } finally { $plate.UnlockBits($bits) }
        [void] [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
        $plate.Save($destination, [Drawing.Imaging.ImageFormat]::Png)
    } finally { $plate.Dispose() }
} finally { $sourceBitmap.Dispose() }

Write-Output $destination
