import ij.IJ
import ij.ImagePlus
import ij.VirtualStack
import ij.WindowManager
import ij.io.DirectoryChooser
import ij.macro.Interpreter
import ij.process.ImageProcessor

// 1. Prompt user for directory
def dc = new DirectoryChooser("Select Folder Containing Z-Plane Movies")
def dirPath = dc.getDirectory()
if (dirPath == null) return

// 2. Find and naturally sort .mov files
def folder = new File(dirPath)
def movieFiles = folder.listFiles().findAll { 
    it.isFile() && it.name.toLowerCase().endsWith(".mov") 
}.sort { a, b -> 
    a.name.replaceAll(/\d+/) { it.padLeft(10, '0') } <=> b.name.replaceAll(/\d+/) { it.padLeft(10, '0') }
}

if (movieFiles.size() < 2) {
    IJ.error("Found fewer than 2 .mov files in:\n" + dirPath)
    return
}

// 3. Enable batch mode to prevent GUI window creation/rendering overhead
boolean prevBatchMode = Interpreter.batchMode
Interpreter.batchMode = true

def imps = []
long startTime = System.currentTimeMillis()
IJ.showStatus("Opening ${movieFiles.size()} movies in batch mode...")

try {
    for (int i = 0; i < movieFiles.size(); i++) {
        def file = movieFiles[i]
        IJ.showProgress(i, movieFiles.size())
        
        def fullPath = file.getAbsolutePath().replace("\\", "/")
        IJ.run("Import Movie Using FFmpeg...", "open=[" + fullPath + "] use_virtual_stack")
        def imp = WindowManager.getCurrentImage()
        
        if (imp == null) {
            IJ.error("Failed to open via FFmpeg plugin:\n" + file.name)
            return
        }
        imps.add(imp)
    }
} finally {
    // Always restore batch mode so the final hyperstack can be displayed
    Interpreter.batchMode = prevBatchMode
    IJ.showProgress(1.0)
}

// 4. Verify matching dimensions
int width = imps[0].getWidth()
int height = imps[0].getHeight()
int numZ = imps.size()
int numT = imps[0].getStackSize()

for (imp in imps) {
    if (imp.getWidth() != width || imp.getHeight() != height) {
        IJ.error("Spatial mismatch: '${imp.getTitle()}' does not match ${width}x${height}.")
        return
    }
    if (imp.getStackSize() != numT) {
        IJ.error("Timepoint mismatch: '${imp.getTitle()}' has ${imp.getStackSize()} frames, expected ${numT}.")
        return
    }
}

// 5. Fast VirtualStack with per-Z last-frame caching (prevents redundant FFmpeg seeks)
class FastHyperstackVirtualStack extends VirtualStack {
    List<ImagePlus> zPlanes
    int numZ
    int numT
    int[] cachedT
    ImageProcessor[] cachedProc

    FastHyperstackVirtualStack(int w, int h, List<ImagePlus> zPlanes, int numT) {
        super(w, h, null, "")
        this.zPlanes = zPlanes
        this.numZ = zPlanes.size()
        this.numT = numT
        this.cachedT = new int[numZ]
        this.cachedProc = new ImageProcessor[numZ]
        Arrays.fill(this.cachedT, -1)
    }

    @Override
    int getSize() {
        return numZ * numT
    }

    @Override
    String getSliceLabel(int n) {
        int zeroBased = n - 1
        int zIdx = zeroBased % numZ
        int tFrame = (zeroBased.intdiv(numZ)) + 1
        return "Z:${zIdx + 1}/${numZ}, T:${tFrame}/${numT} (${zPlanes[zIdx].getTitle()})"
    }

    @Override
    ImageProcessor getProcessor(int n) {
        int zeroBased = n - 1
        int zIdx = zeroBased % numZ
        int tFrame = (zeroBased.intdiv(numZ)) + 1

        // Return cached processor if already decoded for this Z and T
        if (cachedT[zIdx] == tFrame && cachedProc[zIdx] != null) {
            return cachedProc[zIdx]
        }

        ImageProcessor proc = zPlanes[zIdx].getStack().getProcessor(tFrame)
        cachedT[zIdx] = tFrame
        cachedProc[zIdx] = proc
        return proc
    }
}

// 6. Display final 4D Hyperstack
def virtualHyperstack = new FastHyperstackVirtualStack(width, height, imps, numT)
def hyperImp = new ImagePlus(folder.getName(), virtualHyperstack)

hyperImp.setDimensions(1, numZ, numT)
hyperImp.setOpenAsHyperStack(true)
hyperImp.setCalibration(imps[0].getCalibration().copy())
hyperImp.show()

double elapsed = (System.currentTimeMillis() - startTime) / 1000.0
IJ.showStatus(String.format("Ready: %d Z-planes x %d frames loaded in %.1f s", numZ, numT, elapsed))

// Clear the classic ImageJ Log window and print a message to the Log window
IJ.log("\\Clear")
IJ.log("Focal planes: " + numZ)
IJ.log("Time points: " + numT)
