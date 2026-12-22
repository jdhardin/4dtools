//4D Viewer to Hyperstack macro
//Modified August 21, 2026
// Create dialog to obtain input from user
//inputDir = getDirectory("Select a Directory");

waitForUser("4d Viewer Import", "The next dialog will ask you to select a 4d Format file.\nNOTE: If the dataset was saved in a BioFormats-incompatible format,\ndue to a limitation in ImageJ this macro loads movies into RAM.\nFinal file sizes can be large.\n \n Click OK if you want to continue.");
// Open the 4d Format directly as a long text string
path = File.openDialog("Select the 4d Info File");
fileString = File.openAsString(path);
dirString = File.getDirectory(path);
// Get file list in input directory
images = getFileList(dirString);
//Check for movie files in the selected directory
//The 4d Viewer data structure is a series of movies with the name "FocalPlane" + n, where n is non--added number (")1,2...10...etc.).
f = 0;
for (i = 0; i < images.length; i++) {
	if ((indexOf(images[i], ".mov") > 0) || (indexOf(images[i], ".MOV") > 0)) {
		//print("Processing " + inputDir + images[i]);
		firstMovieName = images[i]; 
		f = f + 1;
		}
	}
if (f == 0) {
	showMessage("No movie files found.");
	exit;
	}
//Check that the movie files are in Bioformats-readable form
//Idea courtesy of Melissa Linkert
run("Bio-Formats Macro Extensions");
openableWithBioformats = true;
setBatchMode(true);
id = dirString + firstMovieName;
Ext.openImagePlus(id);
if (nImages == 0) {
  close("Exception");
  print("Bio-Formats incompatibile dataset...");
  openableWithBioformats = false;
  setBatchMode(false);
  //exit;
}
else {
	close();
	setBatchMode(false);
}

if (openableWithBioformats) {
	run("Bio-Formats Importer", "open=[" + dirString + firstMovieName + "] color_mode=Default group_files rois_import=[ROI manager] view=Hyperstack stack_order=XYCZT use_virtual_stack dimensions axis_1_number_of_images=" + f + " axis_1_axis_first_image=1 axis_1_axis_increment=1 contains=[] name=" + firstMovieName + "-" + f + ".mov");
	} else {
	setBatchMode("hide");

// Split the string into an array of lines based on linebreaks
	lines = split(fileString, "\n");

// Loop through each line and split columns by tabs (\t)
	for (i = 0; i < lines.length; i++) {
    	columns = split(lines[i], "\t");
    
    // Process your data here...
    	if ((i == 1) && (columns.length > 1)) {
       //print("Column 1: " + columns[0] + ", Column 2: " + columns[1]);
       	focalPlanes = columns[1];
    }
}
	for (i = 0; i < focalPlanes; i++) {
		print("\nLoading focal plane " + (i + 1) + "...");
		run("Import Movie Using FFmpeg...", "open=[" + dirString + "FocalPlane" + (i+1) + ".mov] convert_to_grayscale frame_sequence=[leave as is]");
		run("Duplicate...", "duplicate");
		selectImage("FocalPlane" + (i+1) + ".mov");
		close;
		selectImage("FocalPlane" + (i+1) + "-1.mov");
	//get total frames; this is a single time point
		if (i == 0) {
			totalTimePoints = nSlices;
		//print("\nTotal time points found: " + totalTimePoints);
		}
	}
	run("Concatenate...", "  all_open title=[Concatenated_Stack]");
	run("Stack to Hyperstack...", "order=xyczt(default) channels=1 slices=" + focalPlanes + " frames=" + totalTimePoints + " display=Grayscale");
	print("\\Clear");
	rename("FocalPlane<1-" + focalPlanes + ">");
	setBatchMode("show");
	print("Focal planes: " + focalPlanes);
	print("Time points: " + totalTimePoints);
	}